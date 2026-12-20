"""Tests for the config, reauth, reconfigure and options flows."""

from __future__ import annotations

from ipaddress import ip_address

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_SCAN_INTERVAL, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.junkers_ems.const import (
    CONF_ALLOW_WRITE,
    CONF_CALORIFIC_VALUE,
    CONF_GAS_METER,
    CONF_GAS_METER_UNIT,
    CONF_HEAT_PUMP_HEAT,
    CONF_MIN_LOCK_TIME,
    CONF_MIN_RUNTIME,
    DOMAIN,
    GAS_UNIT_KWH,
    GAS_UNIT_M3,
)

from .conftest import HOST, MockGateway, setup_entry, update_entry

DISCOVERY = ZeroconfServiceInfo(
    ip_address=ip_address(HOST),
    ip_addresses=[ip_address(HOST)],
    hostname="ems-esp.local.",
    name="ems-esp._http._tcp.local.",
    port=80,
    type="_http._tcp.local.",
    properties={},
)


async def test_user_flow_defaults_to_read_only(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: f" http://{HOST}/ "}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Junkers EMS ({HOST})"
    assert result["data"] == {CONF_HOST: HOST, CONF_ALLOW_WRITE: False}
    assert result["options"] == {CONF_SCAN_INTERVAL: 30}
    assert result["result"].unique_id == "ems-esp"


async def test_user_flow_with_token_interval_and_write(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: HOST,
            CONF_TOKEN: "secret-token",
            CONF_SCAN_INTERVAL: 60,
            CONF_ALLOW_WRITE: True,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: HOST,
        CONF_TOKEN: "secret-token",
        CONF_ALLOW_WRITE: True,
    }
    assert result["options"] == {CONF_SCAN_INTERVAL: 60}
    # With write access the controls exist, and setting up wrote nothing.
    domains = {state.domain for state in hass.states.async_all()}
    assert {"switch", "number", "select"} <= domains
    assert gateway.writes == []


async def test_write_access_needs_a_token(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    user_input = {CONF_HOST: HOST, CONF_SCAN_INTERVAL: 30, CONF_ALLOW_WRITE: True}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_TOKEN: "token_required"}

    # A gateway that accepts commands without a token needs none.
    gateway.system["settings"]["noTokenApi"] = True
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: HOST, CONF_ALLOW_WRITE: True}


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"offline": True}, "cannot_connect"),
        ({"status": 401}, "invalid_auth"),
        ({"status": 500}, "not_ems_esp"),
        ({"system": {"something": "else"}}, "not_ems_esp"),
    ],
)
async def test_user_flow_errors_and_recovery(
    hass: HomeAssistant, gateway: MockGateway, change: dict, error: str
) -> None:
    original = gateway.system
    for key, value in change.items():
        setattr(gateway, key, value)
    gateway.apply()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    gateway.offline, gateway.status, gateway.system = False, 200, original
    gateway.apply()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_unexpected_error(
    hass: HomeAssistant, gateway: MockGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _boom(self):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        "custom_components.junkers_ems.api.EmsEspClient.async_get_system", _boom
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["errors"] == {"base": "unknown"}


async def test_same_gateway_cannot_be_added_twice(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    # Same gateway reached through another address: the host name it reports
    # about itself identifies it.
    gateway._mock.get("http://ems-esp.local/api/system", json=gateway.system)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "ems-esp.local"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_same_address_cannot_be_added_twice(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST}, unique_id=None)
    entry.add_to_hass(hass)
    del gateway.system["network"]["hostname"]
    gateway.apply()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_discovery(hass: HomeAssistant, gateway: MockGateway) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=DISCOVERY
    )
    # First the announced address is shown, nothing can be entered yet.
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    assert result["data_schema"] is None
    assert result["description_placeholders"] == {"name": "ems-esp", "host": HOST}
    flow = hass.config_entries.flow.async_progress_by_handler(DOMAIN)[0]
    assert flow["context"]["title_placeholders"] == {"name": f"ems-esp ({HOST})"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "ems-esp"


async def test_zeroconf_ignores_other_devices(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    gateway.system = {"not": "ems-esp"}
    gateway.apply()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=DISCOVERY
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_ems_esp"


async def test_zeroconf_known_gateway(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=DISCOVERY
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_known_address_without_unique_id(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "ems-esp.local"}).add_to_hass(hass)
    # A gateway that needs a key for reading is still offered, unless known.
    gateway.status = 401
    gateway.apply()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=DISCOVERY
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    result = await mock_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    gateway.status = 401
    gateway.apply()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    gateway.status = 200
    gateway.apply()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "new-key"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_entry.data[CONF_TOKEN] == "new-key"
    assert mock_entry.data[CONF_HOST] == HOST


async def test_reconfigure(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    update_entry(hass, mock_entry, data={**mock_entry.data, CONF_TOKEN: "old"})
    await setup_entry(hass, mock_entry)
    result = await mock_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    gateway._mock.get("http://10.0.0.9/api/system", exc=TimeoutError())
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "10.0.0.9", CONF_ALLOW_WRITE: True}
    )
    assert result["errors"] == {"base": "cannot_connect"}

    gateway.apply()
    gateway._mock.get("http://10.0.0.9/api/system", json=gateway.system)
    gateway._mock.get("http://10.0.0.9/api/boiler", json=gateway.boiler)
    gateway._mock.get("http://10.0.0.9/api/thermostat", json=gateway.thermostat)
    # Write access without a token is not accepted.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "10.0.0.9", CONF_ALLOW_WRITE: True}
    )
    assert result["errors"] == {CONF_TOKEN: "token_required"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "10.0.0.9", CONF_ALLOW_WRITE: False}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    # An empty token field removes the stored token.
    assert mock_entry.data == {CONF_HOST: "10.0.0.9", CONF_ALLOW_WRITE: False}
    assert mock_entry.title == "Junkers EMS (10.0.0.9)"


async def test_reconfigure_to_another_configured_gateway(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: "10.0.0.9"}, unique_id="other"
    ).add_to_hass(hass)
    gateway._mock.get("http://10.0.0.9/api/system", json=gateway.system)
    result = await mock_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "10.0.0.9", CONF_ALLOW_WRITE: False}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_flow(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    hass.states.async_set("sensor.gas", "1000", {"unit_of_measurement": "m³"})
    hass.states.async_set("sensor.heat", "500", {"unit_of_measurement": "kWh"})
    await setup_entry(hass, mock_entry)

    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    # The meter counts in m³ but kWh is selected.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 45,
            CONF_GAS_METER: "sensor.gas",
            CONF_GAS_METER_UNIT: GAS_UNIT_KWH,
        },
    )
    assert result["errors"] == {CONF_GAS_METER_UNIT: "unit_mismatch"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 45,
            CONF_GAS_METER: "sensor.gas",
            CONF_GAS_METER_UNIT: GAS_UNIT_M3,
            CONF_CALORIFIC_VALUE: 10.3,
            CONF_HEAT_PUMP_HEAT: "sensor.heat",
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {
        CONF_SCAN_INTERVAL: 45,
        CONF_GAS_METER: "sensor.gas",
        CONF_GAS_METER_UNIT: GAS_UNIT_M3,
        CONF_CALORIFIC_VALUE: 10.3,
        CONF_HEAT_PUMP_HEAT: "sensor.heat",
    }
    # The entry was reloaded with the new interval.
    assert mock_entry.runtime_data.update_interval.total_seconds() == 45

    # Energy meter with m³ selected is rejected as well; clearing the fields works.
    hass.states.async_set("sensor.gas", "1000", {"unit_of_measurement": "kWh"})
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER: "sensor.gas",
            CONF_GAS_METER_UNIT: GAS_UNIT_M3,
        },
    )
    assert result["errors"] == {CONF_GAS_METER_UNIT: "unit_mismatch"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_SCAN_INTERVAL: 30, CONF_GAS_METER_UNIT: GAS_UNIT_M3},
    )
    await hass.async_block_till_done()
    assert mock_entry.options == {
        CONF_SCAN_INTERVAL: 30,
        CONF_GAS_METER_UNIT: GAS_UNIT_M3,
    }


async def test_options_flow_shows_minimum_times_only_with_write_access(
    hass: HomeAssistant,
    gateway: MockGateway,
    mock_entry: MockConfigEntry,
) -> None:
    # Times stored while write access was allowed are kept, but not shown.
    update_entry(
        hass,
        mock_entry,
        options={CONF_SCAN_INTERVAL: 30, CONF_MIN_RUNTIME: 90, CONF_MIN_LOCK_TIME: 45},
    )
    await setup_entry(hass, mock_entry)
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    fields = {str(key) for key in result["data_schema"].schema}
    assert CONF_MIN_RUNTIME not in fields
    assert CONF_MIN_LOCK_TIME not in fields
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_SCAN_INTERVAL: 40, CONF_GAS_METER_UNIT: GAS_UNIT_M3},
    )
    await hass.async_block_till_done()
    assert mock_entry.options == {
        CONF_SCAN_INTERVAL: 40,
        CONF_GAS_METER_UNIT: GAS_UNIT_M3,
        CONF_MIN_RUNTIME: 90,
        CONF_MIN_LOCK_TIME: 45,
    }


async def test_options_flow_sets_minimum_times(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, write_entry)
    result = await hass.config_entries.options.async_init(write_entry.entry_id)
    fields = {str(key) for key in result["data_schema"].schema}
    assert {CONF_MIN_RUNTIME, CONF_MIN_LOCK_TIME} <= fields
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 30,
            CONF_GAS_METER_UNIT: GAS_UNIT_M3,
            CONF_MIN_RUNTIME: 180,
            CONF_MIN_LOCK_TIME: 20,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert write_entry.options[CONF_MIN_RUNTIME] == 180
    assert write_entry.options[CONF_MIN_LOCK_TIME] == 20
    # The entry was reloaded with the new times, and nothing was written.
    guard = write_entry.runtime_data.release_guard
    assert guard.as_dict()["locked"] is False
    assert gateway.writes == []
