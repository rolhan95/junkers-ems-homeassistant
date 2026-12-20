"""Tests for the diagnostics dump."""

from __future__ import annotations

from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.junkers_ems.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import HOST, MockGateway, setup_entry, update_entry


async def test_diagnostics_contains_raw_values_without_secrets(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    update_entry(hass, mock_entry, data={**mock_entry.data, CONF_TOKEN: "secret-token"})
    gateway.boiler["somethingnew"] = 42  # unknown values are dumped as well
    gateway.apply()
    await setup_entry(hass, mock_entry)

    dump = await async_get_config_entry_diagnostics(hass, mock_entry)
    text = str(dump)
    assert "secret-token" not in text
    assert HOST not in text
    assert dump["entry"]["data"]["token"] == "**REDACTED**"
    assert dump["gateway"]["system"]["network"]["hostname"] == "**REDACTED**"
    assert dump["gateway"]["system"]["system"]["version"] == "3.9.1"

    devices = dump["gateway"]["devices"]
    assert set(devices) == {"boiler", "thermostat", "mixer"}
    assert devices["boiler"]["values"]["somethingnew"] == 42
    assert devices["boiler"]["values"]["dhw"]["curtemp"] == 48.9
    assert devices["thermostat"]["values"]["hc1"]["mode"] == "auto"
    assert "example" in devices["boiler"]["entities"]
    # A device without values is reported with its error instead of failing.
    assert "error" in devices["mixer"]["values"]

    assert dump["coordinator"]["last_update_success"] is True
    assert dump["coordinator"]["update_interval"] == 30
    assert dump["derived"]["burner_starts_last_hour"] == 0


async def test_diagnostics_when_gateway_is_gone(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    gateway.offline = True
    gateway.apply()
    dump = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert dump["gateway"]["system"] == {"error": "EmsEspConnectionError"}
    assert HOST not in str(dump)
    assert dump["gateway"]["devices"] == {}
