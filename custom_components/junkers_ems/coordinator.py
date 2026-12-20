"""Data update coordinator for the Junkers EMS integration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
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
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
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
    EmsEspWriteNotAllowedError,
)
from .const import (
    CONF_ALLOW_WRITE,
    CONF_CALORIFIC_VALUE,
    CONF_GAS_METER,
    CONF_GAS_METER_UNIT,
    CONF_HEAT_PUMP_HEAT,
    CONF_MIN_LOCK_TIME,
    CONF_MIN_RUNTIME,
    DEFAULT_MIN_LOCK_TIME,
    DEFAULT_MIN_RUNTIME,
    DEFAULT_SCAN_INTERVAL,
    DEVICE_BOILER,
    DEVICE_THERMOSTAT,
    DOMAIN,
    FLOW_LIMIT_MAX,
    FLOW_LIMIT_MIN,
    FLOW_LIMIT_MIN_CHANGE,
    FLOW_LIMIT_WRITE_INTERVAL,
    GAS_UNIT_KWH,
    GAS_UNIT_M3,
    HEATING_CIRCUIT,
    LOCK_EFFECT_DELAY,
    MAX_BACKOFF_INTERVAL,
    MIN_BOOST_MINUTES,
    MODE_OPTIONS,
    POLLED_DEVICE_TYPES,
    READBACK_ATTEMPTS,
    READBACK_DELAY,
    STORAGE_VERSION,
)
from .control import ReleaseGuard
from .parsing import get_path, parse_bool, parse_enum, parse_number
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
GAS_RELEASE_CHANGEABLE_FROM = "gas_release_changeable_from"
GAS_LOCK_INEFFECTIVE = "gas_lock_ineffective"

type DerivedValue = float | int | bool | datetime | None

type JunkersEmsConfigEntry = ConfigEntry[JunkersEmsCoordinator]


def _stored_time(value: Any) -> float | None:
    """Return a stored point in time, None if it is not a usable number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


@dataclass(slots=True)
class JunkersEmsData:
    """Everything read from the gateway in one update."""

    system: dict[str, Any]
    devices: dict[str, dict[str, Any] | None]
    derived: dict[str, DerivedValue] = field(default_factory=dict)

    @property
    def gas_locked(self) -> bool | None:
        """Return True if the gateway keeps the heating off (gas lock)."""
        return parse_bool(get_path(self.devices.get(DEVICE_BOILER), "heatingoff"))

    @property
    def flow_limit(self) -> float | int | None:
        """Return the flow temperature limit of the boiler."""
        return parse_number(get_path(self.devices.get(DEVICE_BOILER), "heatingtemp"))

    @property
    def thermostat_mode(self) -> str | None:
        """Return the operating mode of the heating circuit."""
        return parse_enum(
            get_path(self.devices.get(DEVICE_THERMOSTAT), f"{HEATING_CIRCUIT}.mode"),
            MODE_OPTIONS,
        )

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
        # Without the permission the client cannot send a writing request.
        self.allow_write = bool(entry.data.get(CONF_ALLOW_WRITE, False))
        self.client = EmsEspClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data.get(CONF_TOKEN),
            allow_write=self.allow_write,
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
        self._meter_values: dict[str, DerivedValue] = {}
        self._save_pending = False

        # Control of the boiler (only used with write access)
        self.release_guard = ReleaseGuard(
            entry.options.get(CONF_MIN_RUNTIME, DEFAULT_MIN_RUNTIME) * 60,
            entry.options.get(CONF_MIN_LOCK_TIME, DEFAULT_MIN_LOCK_TIME) * 60,
        )
        self.boost_until: datetime | None = None
        self._boost_relock = False
        self._boost_unsub: CALLBACK_TYPE | None = None
        # When a legionella release last locked the boiler again
        self._boost_relocked_at: float | None = None
        # Set when the entry is unloaded: nothing is written after that.
        self._closed = False
        self._flow_limit_written_at: float | None = None
        self._write_lock = asyncio.Lock()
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
            control = stored.get("control")
            if isinstance(control, dict):
                self.release_guard.restore(control.get("release"))
                self._flow_limit_written_at = _stored_time(
                    control.get("flow_limit_written_at")
                )
                self._boost_relocked_at = _stored_time(control.get("boost_relocked_at"))

    def _storage_data(self) -> dict[str, Any]:
        """Return the data to persist."""
        self._save_pending = False
        return {
            "burner": self.burner.as_dict(),
            "gas_meter": self.gas_meter.as_dict(),
            "heat_pump_meter": self.heat_pump_meter.as_dict(),
            "control": {
                "release": self.release_guard.as_dict(),
                "flow_limit_written_at": self._flow_limit_written_at,
                "boost_relocked_at": self._boost_relocked_at,
            },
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

    def _derive(self, data: JunkersEmsData) -> dict[str, DerivedValue]:
        """Update the burner history and compute the derived values."""
        now = dt_util.utcnow()
        ts = now.timestamp()
        day_start = dt_util.start_of_local_day(dt_util.as_local(now)).timestamp()
        boiler = data.devices.get(DEVICE_BOILER)

        starts = parse_number(get_path(boiler, "burnstarts"))
        work_min = parse_number(get_path(boiler, "burnworkmin"))
        if self.burner.update(ts, starts, work_min):
            self._schedule_save()

        derived: dict[str, DerivedValue] = {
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

        # The gas lock is taken over as read: nothing is written here.
        if self.release_guard.observe(ts, data.gas_locked):
            self._schedule_save()
        if self.allow_write:
            derived[GAS_RELEASE_CHANGEABLE_FROM] = self._changeable_from(ts)
            derived[GAS_LOCK_INEFFECTIVE] = self._lock_ineffective(ts, boiler)

        return derived | self._meter_values

    def _changeable_from(self, ts: float) -> datetime | None:
        """Return from when the gas release can be switched again."""
        locked = self.release_guard.locked
        if locked is None:
            return None
        until = self.release_guard.blocked_until(ts, lock=not locked)
        if not locked and self.boost_until is not None:
            until = max(until or 0.0, self.boost_until.timestamp())
        if until is None or until <= ts:
            return None
        return dt_util.utc_from_timestamp(until)

    def _lock_ineffective(
        self, ts: float, boiler: dict[str, Any] | None
    ) -> bool | None:
        """Return True if the boiler keeps heating although it is locked.

        EMS-ESP reports the lock as on even if it cannot send it to the
        boiler, so the reported lock alone does not prove anything.
        """
        locked = self.release_guard.locked
        heating = parse_bool(get_path(boiler, "heatingactive"))
        burner = parse_bool(get_path(boiler, "burngas"))
        if locked is None or heating is None or burner is None:
            return None
        if not locked:
            return False
        since = self.release_guard.in_state_for(ts)
        if since is None or since < LOCK_EFFECT_DELAY:
            return False
        hot_water = parse_bool(get_path(boiler, "tapwateractive")) is True
        return heating and burner and not hot_water

    def _update_meters(self) -> dict[str, DerivedValue]:
        """Read the configured meters and compute today's consumption."""
        options = self.config_entry.options
        today = dt_util.now().date()
        derived: dict[str, DerivedValue] = {}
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

    # --- Writing ------------------------------------------------------------
    #
    # Everything below needs "allow write access". Nothing here runs on its
    # own after a start: a write only happens when a person or an automation
    # asks for it, and the end of a legionella release that was started in
    # this run.

    def _error(
        self, key: str, *, validation: bool = False, **placeholders: str
    ) -> HomeAssistantError:
        """Build a translated error."""
        cls = ServiceValidationError if validation else HomeAssistantError
        return cls(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders=placeholders or None,
        )

    @staticmethod
    def _clock(ts: float) -> str:
        """Format a point in time for an error message (local time)."""
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).strftime("%H:%M")

    @callback
    def async_close(self) -> None:
        """Stop writing for good: the entry is unloaded or was changed.

        Calls that are still waiting for their turn find the permission gone
        and send nothing.
        """
        self._closed = True
        self.client.revoke_write()
        self.async_cancel_boost()

    def _may_write(self) -> bool:
        """Return True if writing is allowed right now.

        Asked again before every step of a write: the permission is the one of
        the loaded config entry, not a copy from the time of the start.
        """
        entry = self.config_entry
        return (
            self.allow_write
            and not self._closed
            and entry.state is ConfigEntryState.LOADED
            and bool(entry.data.get(CONF_ALLOW_WRITE, False))
        )

    async def _async_fresh_data(self) -> JunkersEmsData:
        """Read the values again and return them, or say why nothing is written.

        Every decision about a write is based on what the gateway reports
        right now, not on the last regular poll.
        """
        if not self._may_write():
            raise self._error("write_not_allowed")
        await self.async_refresh()
        if not self._may_write():
            # Unloaded meanwhile: the refresh did not even run.
            raise self._error("write_not_allowed")
        if not self.last_update_success or self.data is None:
            # Connection lost: change nothing, the controller keeps regulating.
            raise self._error("gateway_unavailable")
        system = self.data.system
        if parse_bool(get_path(system, "settings.readonlyMode")) is True:
            raise self._error("gateway_readonly")
        if parse_bool(get_path(system, "system.txpause")) is True:
            raise self._error("gateway_tx_paused")
        return self.data

    async def _async_send(self, device: str, name: str, value: str | float) -> None:
        """Send one value to the gateway."""
        if not self._may_write():
            raise self._error("write_not_allowed")
        try:
            await self.client.async_write(device, name, value)
        except EmsEspWriteNotAllowedError as err:
            raise self._error("write_not_allowed") from err
        except EmsEspAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise self._error("write_auth_failed") from err
        except EmsEspConnectionError as err:
            raise self._error("write_failed", error=str(err)) from err
        except EmsEspError as err:
            raise self._error("write_rejected", error=str(err)) from err

    async def _async_read_back(self, check: Callable[[JunkersEmsData], bool]) -> None:
        """Read the values again until the gateway reports what was written."""
        for attempt in range(READBACK_ATTEMPTS):
            if attempt:
                await asyncio.sleep(READBACK_DELAY)
            await self.async_refresh()
            if self.last_update_success and check(self.data):
                return
        raise self._error("readback_mismatch")

    async def async_set_gas_lock(self, locked: bool) -> None:
        """Lock or release the boiler (``heatingoff``), minimum times apply."""
        async with self._write_lock:
            data = await self._async_fresh_data()
            current = data.gas_locked
            if current is None:
                raise self._error("value_unknown")
            if current is locked:
                return
            ts = dt_util.utcnow().timestamp()
            if locked and self.boost_until is not None:
                until = self.boost_until.timestamp()
                if until > ts:
                    raise self._error(
                        "boost_active", validation=True, time=self._clock(until)
                    )
            if until := self.release_guard.blocked_until(ts, lock=locked):
                raise self._error(
                    "min_runtime_active" if locked else "min_lock_time_active",
                    validation=True,
                    time=self._clock(until),
                )
            await self._async_write_gas_lock(locked)

    async def _async_write_gas_lock(self, locked: bool) -> None:
        """Send the lock, read it back and remember when it changed."""
        await self._async_send(DEVICE_BOILER, "heatingoff", "on" if locked else "off")
        await self._async_read_back(lambda new: new.gas_locked is locked)
        # Keep the time of the change even if Home Assistant stops soon.
        await self.async_save()

    async def async_set_flow_limit(self, value: float) -> None:
        """Set the flow temperature limit of the boiler (``heatingtemp``)."""
        target = round(value)
        if not FLOW_LIMIT_MIN <= target <= FLOW_LIMIT_MAX:
            raise self._error("flow_limit_out_of_range", validation=True)
        async with self._write_lock:
            data = await self._async_fresh_data()
            current = data.flow_limit
            if current is None or data.fahrenheit:
                raise self._error("value_unknown")
            if abs(target - current) < FLOW_LIMIT_MIN_CHANGE:
                return
            ts = dt_util.utcnow().timestamp()
            written_at = self._flow_limit_written_at
            if (
                written_at is not None
                and 0 <= ts - written_at < FLOW_LIMIT_WRITE_INTERVAL
            ):
                raise self._error(
                    "flow_limit_too_soon",
                    validation=True,
                    time=self._clock(written_at + FLOW_LIMIT_WRITE_INTERVAL),
                )
            await self._async_send(DEVICE_BOILER, "heatingtemp", target)
            self._flow_limit_written_at = ts
            await self.async_save()
            await self._async_read_back(lambda new: new.flow_limit == target)

    async def async_set_thermostat_mode(self, mode: str) -> None:
        """Set the operating mode of the heating circuit."""
        if mode not in MODE_OPTIONS:
            raise self._error("value_unknown", validation=True)
        async with self._write_lock:
            data = await self._async_fresh_data()
            if data.thermostat_mode == mode:
                return
            await self._async_send(DEVICE_THERMOSTAT, f"{HEATING_CIRCUIT}/mode", mode)
            await self._async_read_back(lambda new: new.thermostat_mode == mode)

    async def async_legionella_boost(self, duration: timedelta) -> None:
        """Release the boiler once for ``duration``.

        The minimum lock time of a manual lock does not apply: the release is
        limited in time by itself. If the boiler was locked, it is locked
        again afterwards. A boiler that was already released only stays
        protected against locking until then.

        Two rules keep the release from switching the boiler in quick
        succession: it lasts at least ``MIN_BOOST_MINUTES``, and after a
        release has locked the boiler again, the minimum lock time applies to
        the next release as well.
        """
        if duration < timedelta(minutes=MIN_BOOST_MINUTES):
            raise self._error(
                "boost_too_short", validation=True, minutes=str(MIN_BOOST_MINUTES)
            )
        async with self._write_lock:
            data = await self._async_fresh_data()
            was_locked = data.gas_locked
            if was_locked is None:
                raise self._error("value_unknown")
            if was_locked:
                ts = dt_util.utcnow().timestamp()
                relocked_at = self._boost_relocked_at
                if relocked_at is not None:
                    until = relocked_at + self.release_guard.min_lock_time
                    if relocked_at <= ts < until:
                        raise self._error(
                            "min_lock_time_active",
                            validation=True,
                            time=self._clock(until),
                        )
                await self._async_write_gas_lock(False)

            relock = was_locked or (self.boost_until is not None and self._boost_relock)
            self.async_cancel_boost()
            self._boost_relock = relock
            self.boost_until = dt_util.utcnow() + duration
            self._boost_unsub = async_call_later(
                self.hass, duration, self._async_boost_finished
            )
            self._async_update_changeable_from()

    @callback
    def async_cancel_boost(self) -> None:
        """Forget a running legionella release without writing anything."""
        if self._boost_unsub is not None:
            self._boost_unsub()
        self._boost_unsub = None
        self.boost_until = None
        self._boost_relock = False

    async def _async_boost_finished(self, _: datetime) -> None:
        """Lock the boiler again when the legionella release ends."""
        relock = self._boost_relock
        self._boost_unsub = None
        self.boost_until = None
        self._boost_relock = False
        if relock:
            try:
                async with self._write_lock:
                    data = await self._async_fresh_data()
                    # Only if it is still released: nothing is forced.
                    if data.gas_locked is False:
                        await self._async_write_gas_lock(True)
                        self._boost_relocked_at = dt_util.utcnow().timestamp()
                        await self.async_save()
            except HomeAssistantError as err:
                _LOGGER.warning(
                    "The boiler was not locked again after the legionella release: %s",
                    err,
                )
        self._async_update_changeable_from()

    @callback
    def _async_update_changeable_from(self) -> None:
        """Show at once from when the gas release can be switched again."""
        if self.data is None:
            return
        ts = dt_util.utcnow().timestamp()
        self.data.derived[GAS_RELEASE_CHANGEABLE_FROM] = self._changeable_from(ts)
        self.async_update_listeners()
