"""Tests for polling, error handling and dynamic values."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.junkers_ems.const import DOMAIN, MAX_BACKOFF_INTERVAL

from .conftest import MockGateway, entity_id, setup_entry


async def _tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_values_are_read(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)

    def state(platform: str, device: str, key: str) -> str:
        return hass.states.get(entity_id(hass, mock_entry, platform, device, key)).state

    assert state("sensor", "boiler", "curflowtemp") == "52.3"
    assert state("sensor", "boiler", "rettemp") == "41.7"
    assert state("sensor", "boiler", "heatingtemp") == "75"
    assert state("sensor", "boiler", "burnstarts") == "12345"
    assert state("sensor", "boiler", "dhw_curtemp") == "48.9"
    assert state("sensor", "boiler", "servicecode") == "-H"
    assert state("binary_sensor", "boiler", "heatingactive") == STATE_ON
    assert state("binary_sensor", "boiler", "heatingoff") == STATE_OFF
    assert state("sensor", "thermostat", "hc1_mode") == "auto"
    assert state("sensor", "thermostat", "hc1_maxflowtemp") == "75"
    assert state("sensor", "thermostat", "errorcode") == STATE_UNKNOWN
    assert state("sensor", "gateway", "system_version") == "3.9.1"
    assert state("binary_sensor", "gateway", "settings_readonlyMode") == STATE_OFF
    assert state("binary_sensor", "gateway", "system_txpause") == STATE_OFF
    assert state("binary_sensor", "gateway", "bus_busStatus") == STATE_ON

    # burner runtime is reported in minutes and shown in hours
    runtime = hass.states.get(
        entity_id(hass, mock_entry, "sensor", "boiler", "burnworkmin")
    )
    assert runtime.attributes["unit_of_measurement"] == "h"
    assert float(runtime.state) == pytest.approx(456789 / 60, abs=0.01)


async def test_requests_are_sequential_gets(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    calls = gateway._mock.mock_calls
    assert [str(call[1]).rsplit("/", 1)[-1] for call in calls] == [
        "system",
        "boiler",
        "thermostat",
    ]


async def test_readonly_mode_of_gateway_is_shown(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    gateway.system["settings"]["readonlyMode"] = True
    gateway.system["system"]["txpause"] = True
    gateway.system["bus"]["busStatus"] = "disconnected"
    gateway.apply()
    await setup_entry(hass, mock_entry)
    for key, expected in (
        ("settings_readonlyMode", STATE_ON),
        ("system_txpause", STATE_ON),
        ("bus_busStatus", STATE_OFF),
    ):
        entity = entity_id(hass, mock_entry, "binary_sensor", "gateway", key)
        assert hass.states.get(entity).state == expected


async def test_other_value_formats(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    """Booleans as true/false or 1/0, enums as index, Fahrenheit."""
    gateway.boiler["heatingactive"] = True
    gateway.boiler["heatingoff"] = 1
    gateway.boiler["burngas"] = "0"
    gateway.thermostat["hc1"]["mode"] = 1
    gateway.thermostat["hc1"]["modetype"] = "something new"
    gateway.system["settings"]["fahrenheit"] = "true"
    gateway.apply()
    await setup_entry(hass, mock_entry)

    def state(platform: str, device: str, key: str):
        return hass.states.get(entity_id(hass, mock_entry, platform, device, key))

    assert state("binary_sensor", "boiler", "heatingactive").state == STATE_ON
    assert state("binary_sensor", "boiler", "heatingoff").state == STATE_ON
    assert state("binary_sensor", "boiler", "burngas").state == STATE_OFF
    assert state("sensor", "thermostat", "hc1_mode").state == "eco"
    assert state("sensor", "thermostat", "hc1_modetype").state == STATE_UNKNOWN
    # 52.3 °F reported by the gateway is converted to the unit system (°C).
    flow = state("sensor", "boiler", "curflowtemp")
    assert flow.attributes["unit_of_measurement"] == "°C"
    assert float(flow.state) == pytest.approx((52.3 - 32) / 1.8, abs=0.06)


async def test_connection_loss_and_backoff(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, mock_entry)
    coordinator = mock_entry.runtime_data
    flow = entity_id(hass, mock_entry, "sensor", "boiler", "curflowtemp")
    lock = entity_id(hass, mock_entry, "binary_sensor", "boiler", "heatingoff")
    assert coordinator.update_interval == timedelta(seconds=30)

    gateway.offline = True
    gateway.apply()
    await _tick(hass, freezer, 31)
    assert hass.states.get(flow).state == STATE_UNAVAILABLE
    assert hass.states.get(lock).state == STATE_UNAVAILABLE
    assert coordinator.update_interval == timedelta(seconds=60)

    await _tick(hass, freezer, 61)
    assert coordinator.update_interval == timedelta(seconds=120)
    await _tick(hass, freezer, 121)
    assert coordinator.update_interval == timedelta(seconds=240)
    await _tick(hass, freezer, 241)
    assert coordinator.update_interval == timedelta(seconds=MAX_BACKOFF_INTERVAL)
    await _tick(hass, freezer, MAX_BACKOFF_INTERVAL + 1)
    assert coordinator.update_interval == timedelta(seconds=MAX_BACKOFF_INTERVAL)

    # No request is made between two scheduled attempts.
    calls = gateway.calls
    await _tick(hass, freezer, 60)
    assert gateway.calls == calls

    gateway.offline = False
    gateway.apply()
    await _tick(hass, freezer, MAX_BACKOFF_INTERVAL)
    assert hass.states.get(flow).state == "52.3"
    assert coordinator.update_interval == timedelta(seconds=30)
    assert coordinator.failures == 0


async def test_invalid_answer_makes_entities_unavailable(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, mock_entry)
    flow = entity_id(hass, mock_entry, "sensor", "boiler", "curflowtemp")

    gateway.system = {"unexpected": True}
    gateway.apply()
    await _tick(hass, freezer, 31)
    assert hass.states.get(flow).state == STATE_UNAVAILABLE
    assert mock_entry.runtime_data.failures == 1


async def test_missing_values_do_not_break_anything(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    del gateway.boiler["syspress"]
    del gateway.boiler["dhw"]
    gateway.apply()
    await setup_entry(hass, mock_entry)

    registry = er.async_get(hass)
    for key in ("syspress", "dhw_curtemp"):
        assert not registry.async_get_entity_id(
            "sensor", DOMAIN, f"{mock_entry.entry_id}_boiler_{key}"
        )

    # A value that was there disappears: only that entity becomes unavailable.
    flow = entity_id(hass, mock_entry, "sensor", "boiler", "curflowtemp")
    ret = entity_id(hass, mock_entry, "sensor", "boiler", "rettemp")
    del gateway.boiler["curflowtemp"]
    gateway.apply()
    await _tick(hass, freezer, 31)
    assert hass.states.get(flow).state == STATE_UNAVAILABLE
    assert hass.states.get(ret).state == "41.7"

    # Values that show up later are added.
    gateway.boiler["syspress"] = 1.4
    gateway.boiler["curflowtemp"] = 50
    gateway.apply()
    await _tick(hass, freezer, 31)
    assert hass.states.get(flow).state == "50"
    pressure = entity_id(hass, mock_entry, "sensor", "boiler", "syspress")
    assert hass.states.get(pressure).state == "1.4"


async def test_device_missing_on_the_bus(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """No thermostat listed, boiler listed but without values."""
    gateway.system["devices"] = [gateway.system["devices"][0]]
    gateway.boiler = None
    gateway.apply()
    await setup_entry(hass, mock_entry)

    entries = er.async_entries_for_config_entry(er.async_get(hass), mock_entry.entry_id)
    assert {entry.unique_id.split("_")[1] for entry in entries} == {"gateway"}
    # The thermostat was not even requested.
    assert not any("thermostat" in str(call[1]) for call in gateway._mock.mock_calls)

    # Devices without a "devices" list at all are handled as well.
    del gateway.system["devices"]
    gateway.apply()
    await _tick(hass, freezer, 31)
    assert mock_entry.runtime_data.last_update_success
