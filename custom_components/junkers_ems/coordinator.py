"""Data update coordinator for the Junkers EMS integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_HOST,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter, VolumeConverter

from .api import (
    EmsEspAuthError,
    EmsEspBusyError,
    EmsEspClient,
    EmsEspConnectionError,
    EmsEspError,
    EmsEspNotFoundError,
    EmsEspResponseError,
)
from .const import (
    CONF_CALORIFIC_VALUE,
    CONF_GAS_METER,
    CONF_GAS_METER_UNIT,
    CONF_HEAT_PUMP_HEAT,
    DEFAULT_SCAN_INTERVAL,
    DEVICE_BOILER,
    DOMAIN,
    GAS_UNIT_KWH,
    GAS_UNIT_M3,
    MAX_BACKOFF_INTERVAL,
    POLLED_DEVICE_TYPES,
    STORAGE_VERSION,
)
from .parsing import get_path, parse_bool, parse_number
from .tracking import DAY, HOUR, BurnerStatistics, DailyMeter

try:  # Home Assistant 2026.12 and newer
    from homeassistant.helpers.update_coordinator import UpdateFailedUnreachable
except ImportError:  # pragma: no cover - depends on the installed version
    UpdateFailedUnreachable = UpdateFailed  # type: ignore[misc, assignment]

_LOGGER = logging.getLogger(__name__)

SAVE_DELAY = 300

# Keys of the derived values
STARTS_LAST_HOUR = "burner_starts_last_hour"
STARTS_TODAY = "burner_starts_today"
RUNTIME_PER_START_24H = "burner_runtime_per_start_24h"
RUNTIME_PER_START_TOTAL = "burner_runtime_per_start_total"
GAS_VOLUME_TODAY = "gas_volume_today"
GAS_ENERGY_TODAY = "gas_energy_today"
HEAT_PUMP_HEAT_TODAY = "heat_pump_heat_today"
GAS_SHARE_TODAY = "gas_share_today"

type JunkersEmsConfigEntry = ConfigEntry[JunkersEmsCoordinator]


@dataclass(slots=True)
class JunkersEmsData:
    """Everything read from the gateway in one update."""

    system: dict[str, Any]
    devices: dict[str, dict[str, Any] | None]
    derived: dict[str, float | int | None] = field(default_factory=dict)

    def device_info(self, device_type: str) -> dict[str, Any] | None:
        """Return the entry of ``/api/system`` describing an EMS device."""
        devices = self.system.get("devices")
        if not isinstance(devices, list):
            return None
        for device in devices:
            if isinstance(device, dict) and device.get("type") == device_type:
                return device
        return None

    @property
    def fahrenheit(self) -> bool:
        """Return True if EMS-ESP reports temperatures in Fahrenheit."""
        return parse_bool(get_path(self.system, "settings.fahrenheit")) is True


class JunkersEmsCoordinator(DataUpdateCoordinator[JunkersEmsData]):
    """Polls the EMS-ESP gateway and derives the cycling figures."""

    config_entry: JunkersEmsConfigEntry

    def __init__(self, hass: HomeAssistant, entry: JunkersEmsConfigEntry) -> None:
        """Initialize the coordinator."""
        self._base_interval = timedelta(
            seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.data[CONF_HOST]}",
            update_interval=self._base_interval,
        )
        self.client = EmsEspClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data.get(CONF_TOKEN),
        )
        self.failures = 0
        self.gateway_device_id: str | None = None
        self.burner = BurnerStatistics()
        # The stored state of a meter is only taken over for the same sensor
        # and unit, so changing the options starts a meter from scratch.
        gas_entity = entry.options.get(CONF_GAS_METER)
        gas_unit = entry.options.get(CONF_GAS_METER_UNIT, GAS_UNIT_M3)
        self.gas_meter = DailyMeter(f"{gas_entity}|{gas_unit}" if gas_entity else None)
        self.heat_pump_meter = DailyMeter(entry.options.get(CONF_HEAT_PUMP_HEAT))
        self._meter_values: dict[str, float | int | None] = {}
        self._save_pending = False
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )

    async def _async_setup(self) -> None:
        """Restore the history of the derived figures."""
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self.burner.restore(stored.get("burner"))
            self.gas_meter.restore(stored.get("gas_meter"))
            self.heat_pump_meter.restore(stored.get("heat_pump_meter"))

    def _storage_data(self) -> dict[str, Any]:
        """Return the data to persist."""
        self._save_pending = False
        return {
            "burner": self.burner.as_dict(),
            "gas_meter": self.gas_meter.as_dict(),
            "heat_pump_meter": self.heat_pump_meter.as_dict(),
        }

    async def async_save(self) -> None:
        """Persist the history now (used when the entry is unloaded)."""
        await self._store.async_save(self._storage_data())

    def _schedule_save(self) -> None:
        """Persist the history soon.

        A pending save is not pushed back by further changes, otherwise a
        burner that runs for hours would never be written.
        """
        if self._save_pending:
            return
        self._save_pending = True
        self._store.async_delay_save(self._storage_data, SAVE_DELAY)

    async def _async_update_data(self) -> JunkersEmsData:
        """Read system, boiler and thermostat one after the other.

        EMS-ESP answers only one GET at a time, so the requests must not run
        in parallel.
        """
        # The meters belong to other integrations: keep counting them even
        # while the gateway does not answer.
        self._meter_values = self._update_meters()

        try:
            system = await self.client.async_get_system()
            present = {
                device.get("type")
                for device in system.get("devices") or []
                if isinstance(device, dict)
            }
            devices: dict[str, dict[str, Any] | None] = {}
            for device_type in POLLED_DEVICE_TYPES:
                if device_type not in present:
                    devices[device_type] = None
                    continue
                try:
                    devices[device_type] = await self.client.async_get_device(
                        device_type
                    )
                except (
                    EmsEspNotFoundError,
                    EmsEspResponseError,
                    EmsEspConnectionError,
                ) as err:
                    # One device without an answer must not hide the others.
                    # If the gateway is gone, the next poll fails at /api/system.
                    _LOGGER.debug("No data for %s: %s", device_type, err)
                    devices[device_type] = None
        except EmsEspAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except EmsEspBusyError as err:
            # The gateway is there, it is just answering someone else.
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        except EmsEspConnectionError as err:
            self._back_off()
            raise UpdateFailedUnreachable(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        except EmsEspError as err:
            self._back_off()
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="invalid_response",
                translation_placeholders={"error": str(err)},
            ) from err

        if self.failures:
            self.failures = 0
            self.update_interval = self._base_interval

        data = JunkersEmsData(system=system, devices=devices)
        data.derived = self._derive(data)
        return data

    def _back_off(self) -> None:
        """Poll less often while the gateway does not answer."""
        self.failures += 1
        seconds = self._base_interval.total_seconds() * 2 ** min(self.failures, 8)
        self.update_interval = timedelta(
            seconds=max(
                self._base_interval.total_seconds(),
                min(seconds, MAX_BACKOFF_INTERVAL),
            )
        )

    def _derive(self, data: JunkersEmsData) -> dict[str, float | int | None]:
        """Update the burner history and compute the derived values."""
        now = dt_util.utcnow()
        ts = now.timestamp()
        day_start = dt_util.start_of_local_day(dt_util.as_local(now)).timestamp()
        boiler = data.devices.get(DEVICE_BOILER)

        starts = parse_number(get_path(boiler, "burnstarts"))
        work_min = parse_number(get_path(boiler, "burnworkmin"))
        if self.burner.update(ts, starts, work_min):
            self._schedule_save()

        derived: dict[str, float | int | None] = {
            STARTS_LAST_HOUR: None,
            STARTS_TODAY: None,
            RUNTIME_PER_START_24H: None,
            RUNTIME_PER_START_TOTAL: None,
        }
        if starts is not None:
            derived[STARTS_LAST_HOUR] = self.burner.starts_since(ts - HOUR)
            derived[STARTS_TODAY] = self.burner.starts_since(day_start)
            derived[RUNTIME_PER_START_24H] = self.burner.mean_runtime_since(ts - DAY)
            if work_min is not None and starts > 0:
                derived[RUNTIME_PER_START_TOTAL] = work_min / starts

        return derived | self._meter_values

    def _update_meters(self) -> dict[str, float | int | None]:
        """Read the configured meters and compute today's consumption."""
        options = self.config_entry.options
        today = dt_util.now().date()
        derived: dict[str, float | int | None] = {}
        changed = False

        gas_energy: float | None = None
        if gas_entity := options.get(CONF_GAS_METER):
            unit = options.get(CONF_GAS_METER_UNIT, GAS_UNIT_M3)
            reading = self._read_meter(gas_entity, energy=unit == GAS_UNIT_KWH)
            changed |= self.gas_meter.update(today, reading)
            consumed = self.gas_meter.consumed
            if unit == GAS_UNIT_KWH:
                gas_energy = consumed
            else:
                derived[GAS_VOLUME_TODAY] = consumed
                calorific = options.get(CONF_CALORIFIC_VALUE)
                if consumed is not None and calorific:
                    gas_energy = consumed * calorific
            derived[GAS_ENERGY_TODAY] = gas_energy

        if heat_entity := options.get(CONF_HEAT_PUMP_HEAT):
            reading = self._read_meter(heat_entity, energy=True)
            changed |= self.heat_pump_meter.update(today, reading)
            heat = self.heat_pump_meter.consumed
            derived[HEAT_PUMP_HEAT_TODAY] = heat
            share: float | None = None
            if gas_energy is not None and heat is not None and gas_energy + heat > 0:
                share = gas_energy / (gas_energy + heat) * 100
            derived[GAS_SHARE_TODAY] = share

        if changed:
            self._schedule_save()
        return derived

    def _read_meter(self, entity_id: str, *, energy: bool) -> float | None:
        """Return the reading of a meter entity in kWh or in cubic metres."""
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        if not math.isfinite(value):
            return None
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if energy:
            if (
                unit in EnergyConverter.VALID_UNITS
                and unit != UnitOfEnergy.KILO_WATT_HOUR
            ):
                value = EnergyConverter.convert(
                    value, unit, UnitOfEnergy.KILO_WATT_HOUR
                )
        elif unit in VolumeConverter.VALID_UNITS and unit != UnitOfVolume.CUBIC_METERS:
            value = VolumeConverter.convert(value, unit, UnitOfVolume.CUBIC_METERS)
        return value
