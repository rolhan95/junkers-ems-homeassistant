"""Tests for the derived sensors."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_SCAN_INTERVAL, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.junkers_ems.const import (
    CONF_CALORIFIC_VALUE,
    CONF_GAS_METER,
    CONF_GAS_METER_UNIT,
    CONF_HEAT_PUMP_HEAT,
    DOMAIN,
    GAS_UNIT_KWH,
    GAS_UNIT_M3,
)

from .conftest import MockGateway, entity_id, setup_entry, update_entry

GAS = "sensor.gas_meter"
HEAT = "sensor.heat_pump_heat"


async def _tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    # The scheduled refresh runs as a background task.
    await hass.async_block_till_done(wait_background_tasks=True)


def _value(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    return hass.states.get(entity_id(hass, entry, "sensor", "boiler", key)).state


async def test_burner_cycling(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-20 10:00:00+00:00")
    await setup_entry(hass, mock_entry)
    assert _value(hass, mock_entry, "burner_starts_last_hour") == "0"
    assert _value(hass, mock_entry, "burner_starts_today") == "0"
    assert _value(hass, mock_entry, "burner_runtime_per_start_24h") == STATE_UNKNOWN

    # Three starts with 24 burner minutes within 30 minutes.
    gateway.boiler["burnstarts"] += 3
    gateway.boiler["burnworkmin"] += 24
    gateway.apply()
    await _tick(hass, freezer, 1800)
    assert _value(hass, mock_entry, "burner_starts_last_hour") == "3"
    assert _value(hass, mock_entry, "burner_starts_today") == "3"
    assert float(_value(hass, mock_entry, "burner_runtime_per_start_24h")) == 8.0

    # Two hours later without a start: the hour is empty, the day is not.
    await _tick(hass, freezer, 7200)
    assert _value(hass, mock_entry, "burner_starts_last_hour") == "0"
    assert _value(hass, mock_entry, "burner_starts_today") == "3"

    # The total mean exists but is disabled by default.
    registry = er.async_get(hass)
    total = registry.async_get(
        entity_id(
            hass, mock_entry, "sensor", "boiler", "burner_runtime_per_start_total"
        )
    )
    assert total.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_cycling_history_survives_restart(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-20 10:00:00+00:00")
    await setup_entry(hass, mock_entry)
    gateway.boiler["burnstarts"] += 2
    gateway.boiler["burnworkmin"] += 10
    gateway.apply()
    await _tick(hass, freezer, 600)
    assert _value(hass, mock_entry, "burner_starts_last_hour") == "2"

    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    # One more start happens while Home Assistant is down.
    gateway.boiler["burnstarts"] += 1
    gateway.boiler["burnworkmin"] += 5
    gateway.apply()
    freezer.tick(timedelta(seconds=300))
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()

    assert _value(hass, mock_entry, "burner_starts_last_hour") == "3"
    assert float(_value(hass, mock_entry, "burner_runtime_per_start_24h")) == 5.0


async def test_no_cycling_sensors_without_counter(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    del gateway.boiler["burnstarts"]
    gateway.apply()
    await setup_entry(hass, mock_entry)
    assert not er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{mock_entry.entry_id}_boiler_burner_starts_last_hour"
    )


async def test_no_meter_sensors_by_default(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    registry = er.async_get(hass)
    for key in ("gas_volume_today", "gas_energy_today", "gas_share_today"):
        assert not registry.async_get_entity_id(
            "sensor", DOMAIN, f"{mock_entry.entry_id}_boiler_{key}"
        )


async def test_gas_meter_in_cubic_meters_with_share(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-20 10:00:00+00:00")
    hass.states.async_set(GAS, "1000.0", {"unit_of_measurement": "m³"})
    hass.states.async_set(HEAT, "500000", {"unit_of_measurement": "Wh"})
    update_entry(
        hass,
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: GAS,
            CONF_GAS_METER_UNIT: GAS_UNIT_M3,
            CONF_CALORIFIC_VALUE: 10.0,
            CONF_HEAT_PUMP_HEAT: HEAT,
        },
    )
    await setup_entry(hass, mock_entry)
    assert float(_value(hass, mock_entry, "gas_volume_today")) == 0.0
    assert _value(hass, mock_entry, "gas_share_today") == STATE_UNKNOWN

    hass.states.async_set(GAS, "1001.5", {"unit_of_measurement": "m³"})
    hass.states.async_set(HEAT, "545000", {"unit_of_measurement": "Wh"})
    await _tick(hass, freezer, 31)
    assert float(_value(hass, mock_entry, "gas_volume_today")) == 1.5
    assert float(_value(hass, mock_entry, "gas_energy_today")) == 15.0
    # 15 kWh gas and 45 kWh heat pump heat: 25 %
    assert float(_value(hass, mock_entry, "gas_share_today")) == 25.0

    # Meter not available: the values are unknown, nothing breaks.
    hass.states.async_set(GAS, "unavailable")
    await _tick(hass, freezer, 31)
    assert _value(hass, mock_entry, "gas_volume_today") == STATE_UNKNOWN
    assert _value(hass, mock_entry, "gas_share_today") == STATE_UNKNOWN

    hass.states.async_set(GAS, "not a number")
    await _tick(hass, freezer, 31)
    assert _value(hass, mock_entry, "gas_energy_today") == STATE_UNKNOWN


async def test_gas_meter_without_calorific_value(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    hass.states.async_set(GAS, "1000.0", {"unit_of_measurement": "m³"})
    update_entry(
        hass,
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: GAS,
            CONF_GAS_METER_UNIT: GAS_UNIT_M3,
            CONF_HEAT_PUMP_HEAT: HEAT,
        },
    )
    await setup_entry(hass, mock_entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id(
        "sensor", DOMAIN, f"{mock_entry.entry_id}_boiler_gas_volume_today"
    )
    for key in ("gas_energy_today", "gas_share_today"):
        assert not registry.async_get_entity_id(
            "sensor", DOMAIN, f"{mock_entry.entry_id}_boiler_{key}"
        )


async def test_gas_meter_in_kwh_and_cleanup(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-20 10:00:00+00:00")
    hass.states.async_set(GAS, "20000", {"unit_of_measurement": "kWh"})
    update_entry(
        hass,
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: GAS,
            CONF_GAS_METER_UNIT: GAS_UNIT_KWH,
        },
    )
    await setup_entry(hass, mock_entry)
    hass.states.async_set(GAS, "20012.5", {"unit_of_measurement": "kWh"})
    await _tick(hass, freezer, 31)
    assert float(_value(hass, mock_entry, "gas_energy_today")) == pytest.approx(12.5)
    registry = er.async_get(hass)
    unique_id = f"{mock_entry.entry_id}_boiler_gas_energy_today"
    assert not registry.async_get_entity_id(
        "sensor", DOMAIN, f"{mock_entry.entry_id}_boiler_gas_volume_today"
    )

    # Removing the meter in the options removes its sensor.
    update_entry(hass, mock_entry, options={CONF_SCAN_INTERVAL: 30})
    await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert not registry.async_get_entity_id("sensor", DOMAIN, unique_id)


async def test_new_day_resets_daily_values(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-12-20 22:30:00+00:00")  # 23:30 local time
    hass.states.async_set(GAS, "100", {"unit_of_measurement": "kWh"})
    update_entry(
        hass,
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: GAS,
            CONF_GAS_METER_UNIT: GAS_UNIT_KWH,
        },
    )
    await setup_entry(hass, mock_entry)
    gateway.boiler["burnstarts"] += 4
    gateway.apply()
    hass.states.async_set(GAS, "108", {"unit_of_measurement": "kWh"})
    await _tick(hass, freezer, 600)  # 23:40
    assert _value(hass, mock_entry, "burner_starts_today") == "4"
    assert float(_value(hass, mock_entry, "gas_energy_today")) == 8.0

    await _tick(hass, freezer, 900)  # 23:55
    gateway.boiler["burnstarts"] += 1
    gateway.apply()
    hass.states.async_set(GAS, "110", {"unit_of_measurement": "kWh"})
    await _tick(hass, freezer, 900)  # 00:10 on the next day
    assert _value(hass, mock_entry, "burner_starts_today") == "1"
    assert float(_value(hass, mock_entry, "gas_energy_today")) == 2.0


async def test_gas_meter_in_another_volume_unit(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A meter that counts in litres is converted to cubic metres."""
    freezer.move_to("2026-12-20 10:00:00+00:00")
    hass.states.async_set(GAS, "1000000", {"unit_of_measurement": "L"})
    update_entry(
        hass,
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: GAS,
            CONF_GAS_METER_UNIT: GAS_UNIT_M3,
        },
    )
    await setup_entry(hass, mock_entry)
    hass.states.async_set(GAS, "1002500", {"unit_of_measurement": "L"})
    await _tick(hass, freezer, 31)
    assert float(_value(hass, mock_entry, "gas_volume_today")) == pytest.approx(2.5)


async def test_meter_is_counted_while_the_gateway_is_away(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Consumption before midnight must not move into the next day."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-12-20 21:00:00+00:00")  # 22:00 local time
    hass.states.async_set(GAS, "100", {"unit_of_measurement": "kWh"})
    update_entry(
        hass,
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: GAS,
            CONF_GAS_METER_UNIT: GAS_UNIT_KWH,
        },
    )
    await setup_entry(hass, mock_entry)

    gateway.offline = True
    gateway.apply()
    for _ in range(11):  # until 22:55, polling slows down to every 5 minutes
        await _tick(hass, freezer, 300)
    hass.states.async_set(GAS, "120", {"unit_of_measurement": "kWh"})
    for _ in range(37):  # until 02:00
        await _tick(hass, freezer, 300)
    hass.states.async_set(GAS, "123", {"unit_of_measurement": "kWh"})

    gateway.offline = False
    gateway.apply()
    await _tick(hass, freezer, 300)
    assert float(_value(hass, mock_entry, "gas_energy_today")) == pytest.approx(3.0)


async def test_changing_the_meter_starts_from_zero(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-20 10:00:00+00:00")
    hass.states.async_set(GAS, "1200", {"unit_of_measurement": "m³"})
    hass.states.async_set("sensor.gas_energy", "13000", {"unit_of_measurement": "kWh"})
    update_entry(
        hass,
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: GAS,
            CONF_GAS_METER_UNIT: GAS_UNIT_M3,
            CONF_CALORIFIC_VALUE: 10.0,
        },
    )
    await setup_entry(hass, mock_entry)
    hass.states.async_set(GAS, "1203", {"unit_of_measurement": "m³"})
    await _tick(hass, freezer, 31)
    assert float(_value(hass, mock_entry, "gas_energy_today")) == pytest.approx(30.0)

    hass.config_entries.async_update_entry(
        mock_entry,
        options={
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: "sensor.gas_energy",
            CONF_GAS_METER_UNIT: GAS_UNIT_KWH,
        },
    )
    await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert float(_value(hass, mock_entry, "gas_energy_today")) == 0.0
