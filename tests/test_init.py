"""Tests for setup, unload and restart behaviour."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.junkers_ems.const import DOMAIN

from .conftest import HOST, MockGateway, entity_id, setup_entry


async def test_setup_creates_three_devices(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    assert mock_entry.state is ConfigEntryState.LOADED

    registry = dr.async_get(hass)
    devices = {
        next(iter(device.identifiers))[1].removeprefix(
            f"{mock_entry.entry_id}_"
        ): device
        for device in dr.async_entries_for_config_entry(registry, mock_entry.entry_id)
    }
    assert set(devices) == {"gateway", "boiler", "thermostat"}

    gateway_device = devices["gateway"]
    assert gateway_device.sw_version == "3.9.1"
    assert gateway_device.configuration_url == f"http://{HOST}"
    assert gateway_device.name == "EMS-ESP gateway"

    boiler = devices["boiler"]
    assert boiler.name == "Gas boiler"
    assert boiler.manufacturer == "Junkers"
    assert boiler.via_device_id == gateway_device.id
    assert devices["thermostat"].model == "FW200"
    assert devices["thermostat"].via_device_id == gateway_device.id


async def test_only_sensor_platforms_and_no_write_entities(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    entries = er.async_entries_for_config_entry(er.async_get(hass), mock_entry.entry_id)
    assert entries
    assert {entry.domain for entry in entries} == {"sensor", "binary_sensor"}


async def test_setup_retries_when_gateway_is_unreachable(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    gateway.offline = True
    gateway.apply()
    await setup_entry(hass, mock_entry)
    assert mock_entry.state is ConfigEntryState.SETUP_RETRY


async def test_rejected_access_starts_reauth(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    gateway.status = 401
    gateway.apply()
    await setup_entry(hass, mock_entry)
    assert mock_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_restart_takes_over_state_without_writing(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    """After a restart the state read from the gateway is shown as it is."""
    gateway.boiler["heatingoff"] = "on"
    gateway.apply()
    await setup_entry(hass, mock_entry)
    lock = entity_id(hass, mock_entry, "binary_sensor", "boiler", "heatingoff")
    assert hass.states.get(lock).state == STATE_ON

    # The lock is lifted at the gateway while Home Assistant is restarting.
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    gateway.boiler["heatingoff"] = "off"
    gateway.apply()
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(lock).state == STATE_OFF
    # The autouse fixture additionally asserts that only GET requests happened.


async def test_unload_and_remove(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
    hass_storage: dict,
) -> None:
    await setup_entry(hass, mock_entry)
    key = f"{DOMAIN}.{mock_entry.entry_id}"

    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.state is ConfigEntryState.NOT_LOADED
    assert hass_storage[key]["data"]["burner"]["samples"][-1][1] == 12345

    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage
