"""Tests for everything that writes: gas release, flow limit, operating mode."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_SCAN_INTERVAL,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

from custom_components.junkers_ems import coordinator as coordinator_module
from custom_components.junkers_ems.const import (
    CONF_ALLOW_WRITE,
    CONF_MIN_LOCK_TIME,
    CONF_MIN_RUNTIME,
    DOMAIN,
    READBACK_ATTEMPTS,
    SERVICE_LEGIONELLA_BOOST,
)

from .conftest import TOKEN, MockGateway, entity_id, setup_entry, tick, update_entry

pytestmark = pytest.mark.writes

AUTH = f"Bearer {TOKEN}"
LOCK = ("boiler/heatingoff", "on", AUTH)
RELEASE = ("boiler/heatingoff", "off", AUTH)
MINUTE = 60
HOUR = 3600


@pytest.fixture(autouse=True)
def _fast_readback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait between the read-back attempts."""
    monkeypatch.setattr(coordinator_module, "READBACK_DELAY", 0)


def _ids(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    return {
        "switch": entity_id(hass, entry, "switch", "boiler", "gas_release"),
        "number": entity_id(hass, entry, "number", "boiler", "flow_limit"),
        "select": entity_id(hass, entry, "select", "thermostat", "hc1_mode"),
        "lock": entity_id(hass, entry, "binary_sensor", "boiler", "heatingoff"),
        "from": entity_id(
            hass, entry, "sensor", "boiler", "gas_release_changeable_from"
        ),
        "ineffective": entity_id(
            hass, entry, "binary_sensor", "boiler", "gas_lock_ineffective"
        ),
    }


async def _switch(hass: HomeAssistant, entity: str, on: bool) -> None:
    await hass.services.async_call(
        "switch",
        "turn_on" if on else "turn_off",
        {ATTR_ENTITY_ID: entity},
        blocking=True,
    )


async def _set_limit(hass: HomeAssistant, entity: str, value: float) -> None:
    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: entity, "value": value}, blocking=True
    )


async def _select(hass: HomeAssistant, entity: str, option: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: entity, "option": option},
        blocking=True,
    )


async def _boost(hass: HomeAssistant, entity: str, duration: Any) -> None:
    await hass.services.async_call(
        DOMAIN,
        SERVICE_LEGIONELLA_BOOST,
        {ATTR_ENTITY_ID: entity, "duration": duration},
        blocking=True,
    )


async def _reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Unload and set up again, like a restart of Home Assistant."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    await setup_entry(hass, entry)


# --- Setup ---------------------------------------------------------------------


async def test_controls_show_what_the_gateway_reports(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    assert hass.states.get(ids["switch"]).state == STATE_ON
    assert hass.states.get(ids["number"]).state == "75"
    assert hass.states.get(ids["number"]).attributes["min"] == 30
    assert hass.states.get(ids["number"]).attributes["max"] == 75
    assert hass.states.get(ids["select"]).state == "auto"
    assert hass.states.get(ids["select"]).attributes["options"] == [
        "nofrost",
        "eco",
        "heat",
        "auto",
    ]
    assert hass.states.get(ids["from"]).state == STATE_UNKNOWN
    assert hass.states.get(ids["ineffective"]).state == STATE_OFF
    # Setting up only reads.
    assert gateway.writes == []


async def test_controls_appear_when_the_values_show_up(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    gateway.boiler = None
    gateway.thermostat = None
    await setup_entry(hass, write_entry)
    assert not hass.states.async_entity_ids("switch")
    assert not hass.states.async_entity_ids("number")
    assert not hass.states.async_entity_ids("select")

    gateway.boiler = {"heatingoff": "on", "heatingtemp": 60}
    gateway.thermostat = {"hc1": {"mode": "eco"}}
    await tick(hass, freezer, 30)
    ids = _ids(hass, write_entry)
    assert hass.states.get(ids["switch"]).state == STATE_OFF
    assert hass.states.get(ids["number"]).state == "60"
    assert hass.states.get(ids["select"]).state == "eco"

    # A value that disappears makes its control unavailable.
    gateway.boiler = {"heatingtemp": 60}
    gateway.thermostat = {"hc1": {"mode": "party"}}
    await tick(hass, freezer, 30)
    assert hass.states.get(ids["switch"]).state == STATE_UNAVAILABLE
    assert hass.states.get(ids["select"]).state == STATE_UNAVAILABLE
    assert gateway.writes == []


async def test_no_flow_limit_control_with_fahrenheit(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    gateway.system["settings"]["fahrenheit"] = True
    await setup_entry(hass, write_entry)
    assert not hass.states.async_entity_ids("number")
    with pytest.raises(HomeAssistantError) as err:
        await write_entry.runtime_data.async_set_flow_limit(60)
    assert err.value.translation_key == "value_unknown"
    assert gateway.writes == []


async def test_controls_are_removed_when_the_permission_is_withdrawn(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    registry = er.async_get(hass)
    before = er.async_entries_for_config_entry(registry, write_entry.entry_id)
    assert {"switch", "number", "select"} <= {entry.domain for entry in before}

    update_entry(hass, write_entry, data={**write_entry.data, CONF_ALLOW_WRITE: False})
    await _reload(hass, write_entry)
    after = er.async_entries_for_config_entry(registry, write_entry.entry_id)
    assert {entry.domain for entry in after} == {"sensor", "binary_sensor"}
    assert not any(
        entry.unique_id.endswith(("changeable_from", "ineffective")) for entry in after
    )
    with pytest.raises(HomeAssistantError) as err:
        await write_entry.runtime_data.async_set_gas_lock(True)
    assert err.value.translation_key == "write_not_allowed"
    assert gateway.writes == []


# --- Gas release ---------------------------------------------------------------


async def test_lock_and_release_with_minimum_times(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)

    # After a start the history is unknown: the first change is allowed.
    await _switch(hass, ids["switch"], on=False)
    assert gateway.writes == [LOCK]
    assert hass.states.get(ids["switch"]).state == STATE_OFF
    assert hass.states.get(ids["lock"]).state == STATE_ON
    locked_at = dt_util.utcnow().replace(microsecond=0)
    assert dt_util.parse_datetime(hass.states.get(ids["from"]).state) == (
        locked_at + timedelta(minutes=30)
    )

    # Minimum lock time: 30 minutes by default.
    await tick(hass, freezer, 29 * MINUTE)
    with pytest.raises(ServiceValidationError) as err:
        await _switch(hass, ids["switch"], on=True)
    assert err.value.translation_key == "min_lock_time_active"
    assert gateway.writes == [LOCK]

    await tick(hass, freezer, 1 * MINUTE)
    assert hass.states.get(ids["from"]).state == STATE_UNKNOWN
    await _switch(hass, ids["switch"], on=True)
    assert gateway.writes == [LOCK, RELEASE]
    assert hass.states.get(ids["switch"]).state == STATE_ON

    # Minimum runtime: 2 hours by default.
    await tick(hass, freezer, 2 * HOUR - MINUTE)
    with pytest.raises(ServiceValidationError) as err:
        await _switch(hass, ids["switch"], on=False)
    assert err.value.translation_key == "min_runtime_active"
    assert err.value.translation_placeholders["time"]
    assert gateway.writes == [LOCK, RELEASE]

    await tick(hass, freezer, 1 * MINUTE)
    await _switch(hass, ids["switch"], on=False)
    assert gateway.writes == [LOCK, RELEASE, LOCK]


async def test_minimum_times_are_configurable(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    update_entry(
        hass,
        write_entry,
        options={CONF_SCAN_INTERVAL: 30, CONF_MIN_RUNTIME: 10, CONF_MIN_LOCK_TIME: 0},
    )
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _switch(hass, ids["switch"], on=False)
    # No minimum lock time: releasing works at once.
    await _switch(hass, ids["switch"], on=True)
    with pytest.raises(ServiceValidationError):
        await _switch(hass, ids["switch"], on=False)
    await tick(hass, freezer, 10 * MINUTE)
    await _switch(hass, ids["switch"], on=False)
    assert gateway.writes == [LOCK, RELEASE, LOCK]


async def test_nothing_is_written_if_the_state_is_already_right(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    await _switch(hass, _ids(hass, write_entry)["switch"], on=True)
    assert gateway.writes == []


async def test_change_made_elsewhere_starts_the_minimum_time(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    # Somebody locks the boiler in EMS-ESP itself.
    gateway.boiler["heatingoff"] = "on"
    await tick(hass, freezer, 30)
    assert hass.states.get(ids["switch"]).state == STATE_OFF
    with pytest.raises(ServiceValidationError) as err:
        await _switch(hass, ids["switch"], on=True)
    assert err.value.translation_key == "min_lock_time_active"
    assert gateway.writes == []


async def test_read_back_detects_a_value_that_was_not_taken_over(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    gateway.apply_writes = False
    before = gateway.calls
    with pytest.raises(HomeAssistantError) as err:
        await _switch(hass, ids["switch"], on=False)
    assert err.value.translation_key == "readback_mismatch"
    assert gateway.writes == [LOCK]
    # Fresh values first, one write, then everything is read again each time.
    assert gateway.calls - before == 3 + 1 + 3 * READBACK_ATTEMPTS
    assert hass.states.get(ids["switch"]).state == STATE_ON


async def test_read_back_waits_for_a_late_confirmation(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    gateway.apply_writes = False
    original = gateway._get
    reads = 0

    async def _late(method: str, url: Any, data: Any) -> Any:
        nonlocal reads
        if url.path.endswith("/boiler"):
            reads += 1
            if reads == 3:
                gateway.boiler["heatingoff"] = "on"
        return await original(method, url, data)

    gateway._get = _late
    gateway.apply()
    await _switch(hass, ids["switch"], on=False)
    # Once before the write, twice to read back.
    assert reads == 3
    assert hass.states.get(ids["switch"]).state == STATE_OFF


# --- Restart ---------------------------------------------------------------------


async def test_restart_takes_over_the_state_and_writes_nothing(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    assert hass.states.get(ids["switch"]).state == STATE_OFF

    # The boiler is released at the gateway while Home Assistant is down.
    assert await hass.config_entries.async_unload(write_entry.entry_id)
    await hass.async_block_till_done()
    gateway.boiler["heatingoff"] = "off"
    await setup_entry(hass, write_entry)
    assert hass.states.get(ids["switch"]).state == STATE_ON
    assert gateway.writes == []

    # The change counts from the moment it was noticed.
    with pytest.raises(ServiceValidationError) as err:
        await _switch(hass, ids["switch"], on=False)
    assert err.value.translation_key == "min_runtime_active"
    assert gateway.writes == []


async def test_minimum_time_survives_a_restart(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _switch(hass, ids["switch"], on=False)
    await tick(hass, freezer, 10 * MINUTE)

    await _reload(hass, write_entry)
    assert hass.states.get(ids["switch"]).state == STATE_OFF
    with pytest.raises(ServiceValidationError) as err:
        await _switch(hass, ids["switch"], on=True)
    assert err.value.translation_key == "min_lock_time_active"

    await tick(hass, freezer, 20 * MINUTE)
    await _switch(hass, ids["switch"], on=True)
    assert gateway.writes == [LOCK, RELEASE]


# --- Gateway cannot take commands ------------------------------------------------


async def test_connection_loss_changes_nothing(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    gateway.offline = True
    await tick(hass, freezer, 30)
    assert hass.states.get(ids["switch"]).state == STATE_UNAVAILABLE

    await _switch(hass, ids["switch"], on=False)
    coordinator = write_entry.runtime_data
    for call in (
        coordinator.async_set_gas_lock(True),
        coordinator.async_set_flow_limit(60),
        coordinator.async_set_thermostat_mode("eco"),
        coordinator.async_legionella_boost(timedelta(hours=1)),
    ):
        with pytest.raises(HomeAssistantError) as err:
            await call
        assert err.value.translation_key == "gateway_unavailable"
    assert gateway.writes == []


@pytest.mark.parametrize(
    ("path", "key"),
    [
        (("settings", "readonlyMode"), "gateway_readonly"),
        (("system", "txpause"), "gateway_tx_paused"),
    ],
)
async def test_gateway_that_does_not_send_gets_no_commands(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    path: tuple[str, str],
    key: str,
) -> None:
    gateway.system[path[0]][path[1]] = True
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    with pytest.raises(HomeAssistantError) as err:
        await _switch(hass, ids["switch"], on=False)
    assert err.value.translation_key == key
    with pytest.raises(HomeAssistantError):
        await _set_limit(hass, ids["number"], 60)
    with pytest.raises(HomeAssistantError):
        await _select(hass, ids["select"], "eco")
    assert gateway.writes == []


async def test_rejected_token_starts_reauth(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    gateway.write_status = 401
    with pytest.raises(HomeAssistantError) as err:
        await _switch(hass, ids["switch"], on=False)
    assert err.value.translation_key == "write_auth_failed"
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]
    assert hass.states.get(ids["switch"]).state == STATE_ON


@pytest.mark.parametrize(
    ("change", "key"),
    [
        ({"write_status": 400}, "write_rejected"),
        ({"write_offline": True}, "write_failed"),
    ],
)
async def test_failed_write_is_reported(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    change: dict[str, Any],
    key: str,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    for name, value in change.items():
        setattr(gateway, name, value)
    with pytest.raises(HomeAssistantError) as err:
        await _switch(hass, ids["switch"], on=False)
    assert err.value.translation_key == key
    assert err.value.translation_placeholders["error"]
    assert hass.states.get(ids["switch"]).state == STATE_ON


async def test_unknown_lock_state_is_not_changed(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    del gateway.boiler["heatingoff"]
    await tick(hass, freezer, 30)
    coordinator = write_entry.runtime_data
    for call in (
        coordinator.async_set_gas_lock(True),
        coordinator.async_legionella_boost(timedelta(hours=1)),
    ):
        with pytest.raises(HomeAssistantError) as err:
            await call
        assert err.value.translation_key == "value_unknown"
    assert gateway.writes == []


# --- Legionella release ----------------------------------------------------------


async def test_legionella_release_of_a_locked_boiler(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _switch(hass, ids["switch"], on=False)

    # The release works although the minimum lock time is still running.
    await _boost(hass, ids["switch"], {"hours": 1})
    started = dt_util.utcnow().replace(microsecond=0)
    assert gateway.writes == [LOCK, RELEASE]
    assert hass.states.get(ids["switch"]).state == STATE_ON
    assert dt_util.parse_datetime(hass.states.get(ids["from"]).state) == (
        started + timedelta(hours=2)
    )

    # Locking by hand is refused while the release runs.
    with pytest.raises(ServiceValidationError) as err:
        await _switch(hass, ids["switch"], on=False)
    assert err.value.translation_key == "boost_active"

    await tick(hass, freezer, 59 * MINUTE)
    assert gateway.writes == [LOCK, RELEASE]
    # At the end the boiler is locked again, the minimum runtime does not apply.
    await tick(hass, freezer, 1 * MINUTE)
    assert gateway.writes == [LOCK, RELEASE, LOCK]
    assert hass.states.get(ids["switch"]).state == STATE_OFF
    assert write_entry.runtime_data.boost_until is None


async def test_legionella_release_of_a_released_boiler_only_protects_it(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _boost(hass, ids["switch"], "01:00:00")
    started = dt_util.utcnow().replace(microsecond=0)
    assert dt_util.parse_datetime(hass.states.get(ids["from"]).state) == (
        started + timedelta(hours=1)
    )
    with pytest.raises(ServiceValidationError):
        await _switch(hass, ids["switch"], on=False)
    await tick(hass, freezer, 61 * MINUTE)
    # It was released before, so it stays released.
    assert gateway.writes == []
    assert hass.states.get(ids["switch"]).state == STATE_ON
    await _switch(hass, ids["switch"], on=False)
    assert gateway.writes == [LOCK]


async def test_second_legionella_release_replaces_the_first(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _boost(hass, ids["switch"], {"hours": 3})
    await tick(hass, freezer, 30 * MINUTE)
    # Shorten it: the boiler is still locked again at the new end.
    await _boost(hass, ids["switch"], {"minutes": 15})
    await tick(hass, freezer, 14 * MINUTE)
    assert gateway.writes == [RELEASE]
    await tick(hass, freezer, 1 * MINUTE)
    assert gateway.writes == [RELEASE, LOCK]
    await tick(hass, freezer, 3 * HOUR)
    assert gateway.writes == [RELEASE, LOCK]


async def test_legionella_release_ends_without_writing_if_the_gateway_is_away(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _boost(hass, ids["switch"], {"hours": 1})
    gateway.offline = True
    await tick(hass, freezer, 61 * MINUTE)
    assert gateway.writes == [RELEASE]
    assert write_entry.runtime_data.boost_until is None
    assert "not locked again" in caplog.text


async def test_legionella_release_does_not_survive_a_restart(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _boost(hass, ids["switch"], {"hours": 1})
    await _reload(hass, write_entry)
    await tick(hass, freezer, 2 * HOUR)
    # Nothing is written on its own after a restart: the boiler stays released.
    assert gateway.writes == [RELEASE]
    assert hass.states.get(ids["switch"]).state == STATE_ON


@pytest.mark.parametrize("duration", [{"seconds": -10}, {"hours": 25}, "nonsense"])
async def test_legionella_release_checks_the_duration(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    duration: Any,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    with pytest.raises(vol.Invalid):
        await _boost(hass, ids["switch"], duration)
    assert write_entry.runtime_data.boost_until is None


# --- Lock without effect ---------------------------------------------------------


async def test_lock_without_effect_is_reported(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    gateway.boiler |= {"heatingoff": "on", "heatingactive": "on", "burngas": "on"}
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    # The boiler gets some time to react.
    assert hass.states.get(ids["ineffective"]).state == STATE_OFF
    await tick(hass, freezer, 4 * MINUTE)
    assert hass.states.get(ids["ineffective"]).state == STATE_OFF
    await tick(hass, freezer, 1 * MINUTE)
    assert hass.states.get(ids["ineffective"]).state == STATE_ON

    # Hot water preparation is not what the lock is about.
    gateway.boiler["tapwateractive"] = "on"
    await tick(hass, freezer, 30)
    assert hass.states.get(ids["ineffective"]).state == STATE_OFF

    gateway.boiler |= {"tapwateractive": "off", "burngas": "off"}
    await tick(hass, freezer, 30)
    assert hass.states.get(ids["ineffective"]).state == STATE_OFF

    del gateway.boiler["burngas"]
    await tick(hass, freezer, 30)
    assert hass.states.get(ids["ineffective"]).state == STATE_UNKNOWN


# --- Flow temperature limit ------------------------------------------------------


async def test_flow_limit_rate_and_minimum_change(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)

    await _set_limit(hass, ids["number"], 60)
    assert gateway.writes == [("boiler/heatingtemp", 60, AUTH)]
    assert hass.states.get(ids["number"]).state == "60"

    # At most one write in 15 minutes.
    await tick(hass, freezer, 14 * MINUTE)
    with pytest.raises(ServiceValidationError) as err:
        await _set_limit(hass, ids["number"], 65)
    assert err.value.translation_key == "flow_limit_too_soon"
    assert len(gateway.writes) == 1

    # The same value is no change and no error, not even within the 15 minutes.
    await _set_limit(hass, ids["number"], 60)
    assert len(gateway.writes) == 1

    await tick(hass, freezer, 1 * MINUTE)
    await _set_limit(hass, ids["number"], 65)
    assert gateway.writes[-1] == ("boiler/heatingtemp", 65, AUTH)
    assert len(gateway.writes) == 2


async def test_flow_limit_needs_a_change_of_one_kelvin(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    gateway.boiler["heatingtemp"] = 60.4
    await setup_entry(hass, write_entry)
    coordinator = write_entry.runtime_data
    await coordinator.async_set_flow_limit(61)
    assert gateway.writes == []
    await coordinator.async_set_flow_limit(62)
    assert gateway.writes == [("boiler/heatingtemp", 62, AUTH)]


async def test_flow_limit_range_is_fixed(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    for value in (29, 76):
        with pytest.raises(ServiceValidationError):
            await _set_limit(hass, ids["number"], value)
        with pytest.raises(ServiceValidationError) as err:
            await write_entry.runtime_data.async_set_flow_limit(value)
        assert err.value.translation_key == "flow_limit_out_of_range"
    assert gateway.writes == []


async def test_flow_limit_rate_survives_a_restart(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _set_limit(hass, ids["number"], 60)
    await _reload(hass, write_entry)
    with pytest.raises(ServiceValidationError) as err:
        await _set_limit(hass, ids["number"], 50)
    assert err.value.translation_key == "flow_limit_too_soon"
    assert len(gateway.writes) == 1


async def test_flow_limit_read_back(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    gateway.apply_writes = False
    with pytest.raises(HomeAssistantError) as err:
        await _set_limit(hass, ids["number"], 60)
    assert err.value.translation_key == "readback_mismatch"
    assert hass.states.get(ids["number"]).state == "75"


# --- Operating mode --------------------------------------------------------------


async def test_operating_mode(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    ids = _ids(hass, write_entry)
    await _select(hass, ids["select"], "eco")
    assert gateway.writes == [("thermostat/hc1/mode", "eco", AUTH)]
    assert hass.states.get(ids["select"]).state == "eco"

    # The same mode again writes nothing.
    await _select(hass, ids["select"], "eco")
    assert len(gateway.writes) == 1

    gateway.apply_writes = False
    with pytest.raises(HomeAssistantError) as err:
        await _select(hass, ids["select"], "heat")
    assert err.value.translation_key == "readback_mismatch"
    assert hass.states.get(ids["select"]).state == "eco"

    with pytest.raises(ServiceValidationError):
        await write_entry.runtime_data.async_set_thermostat_mode("party")
    assert len(gateway.writes) == 2
