"""Tests for the limits on everything the gateway sends and on writing.

The gateway is not trusted: its answers are bounded, redirects are not
followed, its texts are cleaned, and nothing is written once the permission
is gone.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from ipaddress import ip_address
from typing import Any

from aiohttp import ClientConnectionError
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_ZEROCONF
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.junkers_ems import coordinator as coordinator_module
from custom_components.junkers_ems.api import (
    EmsEspClient,
    EmsEspCommandError,
    EmsEspConnectionError,
    EmsEspResponseError,
    EmsEspWriteNotAllowedError,
)
from custom_components.junkers_ems.const import (
    CONF_ALLOW_WRITE,
    DOMAIN,
    MAX_DIAGNOSTIC_DEVICES,
    MAX_ERROR_TEXT_LENGTH,
    MAX_RESPONSE_BYTES,
    MAX_TEXT_LENGTH,
    MIN_BOOST_MINUTES,
    SERVICE_LEGIONELLA_BOOST,
)
from custom_components.junkers_ems.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.junkers_ems.parsing import (
    clean_text,
    parse_device_type,
    parse_hostname,
    parse_text,
)

from .conftest import (
    BASE,
    HOST,
    SYSTEM,
    TOKEN,
    MockGateway,
    entity_id,
    setup_entry,
    tick,
    update_entry,
)

AUTH = f"Bearer {TOKEN}"
LOCK = ("boiler/heatingoff", "on", AUTH)
RELEASE = ("boiler/heatingoff", "off", AUTH)
MINUTE = 60

OTHER_HOST = "192.168.1.66"


@pytest.fixture(autouse=True)
def _fast_readback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait between the read-back attempts."""
    monkeypatch.setattr(coordinator_module, "READBACK_DELAY", 0)


def _client(hass: HomeAssistant, *, allow_write: bool = False) -> EmsEspClient:
    return EmsEspClient(
        async_get_clientsession(hass), HOST, TOKEN, allow_write=allow_write
    )


def _discovery(host: str, name: str = "ems-esp") -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address(host),
        ip_addresses=[ip_address(host)],
        hostname=f"{name}.local.",
        name=f"{name}._http._tcp.local.",
        port=80,
        type="_http._tcp.local.",
        properties={},
    )


# --- Size of an answer ---------------------------------------------------------


async def test_answer_within_the_limit_is_read(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    padding = "x" * (MAX_RESPONSE_BYTES - 1024)
    aioclient_mock.get(f"{BASE}/boiler", json={"padding": padding})
    assert (await _client(hass).async_get_device("boiler"))["padding"] == padding


async def test_answer_beyond_the_limit_is_refused(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Without a length in the header the reading stops at the limit."""
    aioclient_mock.get(
        f"{BASE}/boiler", json={"padding": "x" * (MAX_RESPONSE_BYTES + 1)}
    )
    with pytest.raises(EmsEspResponseError, match="too large"):
        await _client(hass).async_get_device("boiler")


async def test_announced_size_beyond_the_limit_is_refused_unread(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(
        f"{BASE}/boiler",
        json={"heatingoff": "off"},
        headers={"Content-Length": str(MAX_RESPONSE_BYTES + 1)},
    )
    with pytest.raises(EmsEspResponseError, match="too large"):
        await _client(hass).async_get_device("boiler")


async def test_compressed_answer_is_refused(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Compression is not asked for: a compressed answer is not unpacked."""
    aioclient_mock.get(
        f"{BASE}/boiler", content=b"\x1f\x8b", headers={"Content-Encoding": "gzip"}
    )
    with pytest.raises(EmsEspResponseError, match="compressed"):
        await _client(hass).async_get_device("boiler")
    assert aioclient_mock.mock_calls[0][3]["Accept-Encoding"] == "identity"


async def test_deeply_nested_answer_is_not_valid(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/boiler", content=b"[" * 100_000)
    with pytest.raises(EmsEspResponseError, match="not valid JSON"):
        await _client(hass).async_get_device("boiler")


async def test_empty_answer_is_not_valid(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/boiler", content=b"")
    with pytest.raises(EmsEspResponseError, match="empty"):
        await _client(hass).async_get_device("boiler")


# --- Redirects -------------------------------------------------------------------


class _RecordingSession:
    """Stands in for the HTTP session and keeps how it was called."""

    def __init__(self, status: int) -> None:
        self.status = status
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def _answer(self, method: str, url: str, kwargs: dict[str, Any]) -> Any:
        self.calls.append((method, url, kwargs))
        return AiohttpClientMockResponse(
            method,
            url,
            status=self.status,
            headers={"Location": "http://192.168.1.1/admin?reboot=1"},
        )

    async def get(self, url: str, **kwargs: Any) -> Any:
        return self._answer("GET", url, kwargs)

    async def post(self, url: str, **kwargs: Any) -> Any:
        return self._answer("POST", url, kwargs)


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_redirect_is_not_followed(status: int) -> None:
    session = _RecordingSession(status)
    client = EmsEspClient(session, HOST, TOKEN, allow_write=True)  # type: ignore[arg-type]

    with pytest.raises(EmsEspResponseError, match=f"HTTP {status}"):
        await client.async_get_system()
    with pytest.raises(EmsEspResponseError, match=f"HTTP {status}"):
        await client.async_write("boiler", "heatingoff", "on")

    # One request each, to the gateway only, with redirects switched off.
    assert [(method, url) for method, url, _ in session.calls] == [
        ("GET", f"{BASE}/system"),
        ("POST", f"{BASE}/boiler/heatingoff"),
    ]
    for _, _, kwargs in session.calls:
        assert kwargs["allow_redirects"] is False
        assert kwargs["auto_decompress"] is False


# --- Texts of the gateway --------------------------------------------------------


def test_clean_text_is_one_bounded_line() -> None:
    assert clean_text("  EA(227)\t12.11.2026 \r\n 08:15 ") == "EA(227) 12.11.2026 08:15"
    assert clean_text("a\x1b[31mb\x00c") == "a [31mb c"
    assert clean_text("x" * 10_000) == "x" * MAX_TEXT_LENGTH
    assert clean_text("x" * 10_000, 20) == "x" * 20
    assert clean_text("\n\r\t") == ""


def test_parse_text_is_bounded() -> None:
    assert parse_text("y" * 5_000) == "y" * MAX_TEXT_LENGTH
    assert parse_text("first\nsecond") == "first second"
    assert parse_text("\x00") is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("ems-esp", "ems-esp"),
        (" EMS-ESP ", "ems-esp"),
        ("gateway_2", "gateway_2"),
        ("a" * 63, "a" * 63),
        ("a" * 64, None),
        ("ems-esp\nx", None),
        ("-ems", None),
        ("ems esp", None),
        ("ems/../esp", None),
        ("", None),
        (None, None),
        (17, None),
    ],
)
def test_parse_hostname(value: Any, expected: str | None) -> None:
    assert parse_hostname(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("boiler", "boiler"),
        ("temperaturesensor", "temperaturesensor"),
        ("Boiler", None),
        ("boiler/heatingoff", None),
        ("../system", None),
        ("b" * 33, None),
        ("", None),
        (5, None),
    ],
)
def test_parse_device_type(value: Any, expected: str | None) -> None:
    assert parse_device_type(value) == expected


async def test_long_texts_do_not_become_long_states(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    """A state stays within the limit of Home Assistant, whatever is sent."""
    gateway.boiler["lastcode"] = "E" * 100_000
    gateway.boiler["servicecode"] = "line one\nline two"
    gateway.system["system"]["version"] = "9" * 100_000
    gateway.system["system"]["model"] = "M" * 100_000
    gateway.system["devices"][0]["name"] = "N" * 100_000
    gateway.apply()
    await setup_entry(hass, mock_entry)

    lastcode = hass.states.get(
        entity_id(hass, mock_entry, "sensor", "boiler", "lastcode")
    )
    assert lastcode.state == "E" * MAX_TEXT_LENGTH
    servicecode = hass.states.get(
        entity_id(hass, mock_entry, "sensor", "boiler", "servicecode")
    )
    assert servicecode.state == "line one line two"

    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, mock_entry.entry_id):
        for text in (device.model, device.sw_version, device.manufacturer):
            assert text is None or len(text) <= MAX_TEXT_LENGTH


@pytest.mark.writes
async def test_message_of_a_rejected_write_is_one_bounded_line(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The gateway cannot add lines to the log through its error text."""
    forged = (
        "no\r\n2026-12-20 03:14:07.123 WARNING (MainThread) [homeassistant] forged"
        "\x1b[2K" + "x" * 5_000
    )
    aioclient_mock.post(
        f"{BASE}/boiler/heatingoff", status=400, json={"message": forged}
    )
    with pytest.raises(EmsEspCommandError) as err:
        await _client(hass, allow_write=True).async_write("boiler", "heatingoff", "on")
    text = str(err.value)
    assert text.startswith("no 2026-12-20 03:14:07.123 WARNING")
    assert len(text) == MAX_ERROR_TEXT_LENGTH
    assert text.isprintable()


@pytest.mark.writes
@pytest.mark.parametrize("message", [None, 17, ["a"], {"b": 1}, "", "\n"])
async def test_rejected_write_without_a_usable_message(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, message: Any
) -> None:
    aioclient_mock.post(
        f"{BASE}/boiler/heatingoff", status=400, json={"message": message}
    )
    with pytest.raises(EmsEspCommandError, match=r"^command failed$"):
        await _client(hass, allow_write=True).async_write("boiler", "heatingoff", "on")


async def test_connection_error_text_is_one_bounded_line(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(
        f"{BASE}/system", exc=ClientConnectionError("refused\nforged line" + "y" * 900)
    )
    with pytest.raises(EmsEspConnectionError) as err:
        await _client(hass).async_get_system()
    text = str(err.value)
    assert "refused forged line" in text
    assert text.isprintable()
    assert len(text) < MAX_ERROR_TEXT_LENGTH + 60


# --- Diagnostics -----------------------------------------------------------------


async def test_diagnostics_reads_a_bounded_list_of_plain_device_types(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    gateway.system["devices"] = [
        {"type": "boiler"},
        {"type": "boiler"},
        {"type": "../system"},
        {"type": "boiler/heatingoff"},
        {"type": 5},
        "nonsense",
        *({"type": f"device{number}"} for number in range(5_000)),
    ]
    gateway.apply()
    before = gateway.calls

    dump = await async_get_config_entry_diagnostics(hass, mock_entry)
    devices = dump["gateway"]["devices"]
    assert len(devices) == MAX_DIAGNOSTIC_DEVICES
    assert list(devices)[:2] == ["boiler", "device0"]
    assert all(name.isalnum() for name in devices)
    # The system once, then values and entities of each device.
    assert gateway.calls - before == 1 + 2 * MAX_DIAGNOSTIC_DEVICES


async def test_diagnostics_with_a_device_list_that_is_none(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    gateway.system["devices"] = {"type": "boiler"}
    gateway.apply()
    dump = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert dump["gateway"]["devices"] == {}


# --- Discovery -------------------------------------------------------------------


async def test_discovery_does_not_take_over_an_unusable_name(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    """A name of any length from the answer never becomes the identity."""
    gateway.system["network"]["hostname"] = "h" * 100_000
    gateway.apply()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(HOST)
    )
    assert result["step_id"] == "zeroconf_confirm"
    flow = hass.config_entries.flow.async_progress_by_handler(DOMAIN)[0]
    assert flow["context"]["unique_id"] == "ems-esp"
    assert flow["context"]["title_placeholders"] == {"name": f"ems-esp ({HOST})"}


async def test_discovery_without_any_usable_name_is_dropped(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    gateway.system["network"]["hostname"] = "not a host name"
    gateway.apply()
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=_discovery(HOST, name="ems_esp " + "x" * 80),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_ems_esp"


async def test_same_announcement_twice_gives_one_entry_in_the_list(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(HOST)
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(HOST)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_in_progress"
    assert len(hass.config_entries.flow.async_progress_by_handler(DOMAIN)) == 1


async def test_second_device_with_the_same_name_does_not_hide_the_first(
    hass: HomeAssistant, gateway: MockGateway, aioclient_mock: AiohttpClientMocker
) -> None:
    """Whoever announces a name first cannot push the real gateway aside."""
    aioclient_mock.get(f"http://{OTHER_HOST}/api/system", json=SYSTEM)

    first = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(OTHER_HOST)
    )
    second = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(HOST)
    )
    assert first["step_id"] == second["step_id"] == "zeroconf_confirm"
    assert first["description_placeholders"]["host"] == OTHER_HOST
    assert second["description_placeholders"]["host"] == HOST

    # Both are listed, and the address tells them apart.
    titles = {
        flow["context"]["title_placeholders"]["name"]
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    }
    assert titles == {f"ems-esp ({OTHER_HOST})", f"ems-esp ({HOST})"}

    # Setting up the real one works and stores its own address.
    result = await hass.config_entries.flow.async_configure(second["flow_id"], {})
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == HOST
    # The other card is gone with it.
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []


async def test_https_address_is_kept_by_the_config_flow(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    base = "https://ems-esp.example.org/api"
    aioclient_mock.get(f"{base}/system", json=SYSTEM)
    aioclient_mock.get(f"{base}/boiler", json={"heatingoff": "off"})
    aioclient_mock.get(f"{base}/thermostat", status=404)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: " https://EMS-ESP.example.org/ "}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == "https://ems-esp.example.org"
    assert all(str(call[1]).startswith(base) for call in aioclient_mock.mock_calls)


# --- Writing after the permission is gone ----------------------------------------


@pytest.mark.writes
async def test_nothing_is_written_after_the_entry_is_unloaded(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, write_entry)
    coordinator = write_entry.runtime_data
    assert await hass.config_entries.async_unload(write_entry.entry_id)
    await hass.async_block_till_done()
    before = gateway.calls

    for write in (
        coordinator.async_set_gas_lock(True),
        coordinator.async_set_flow_limit(60),
        coordinator.async_set_thermostat_mode("eco"),
        coordinator.async_legionella_boost(timedelta(hours=1)),
    ):
        with pytest.raises(HomeAssistantError) as err:
            await write
        assert err.value.translation_key == "write_not_allowed"
    with pytest.raises(EmsEspWriteNotAllowedError):
        await coordinator.client.async_write("boiler", "heatingoff", "on")

    assert gateway.writes == []
    assert gateway.calls == before


@pytest.mark.writes
async def test_waiting_writes_send_nothing_after_the_entry_is_unloaded(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    """Calls that queue up behind another write end with the permission."""
    await setup_entry(hass, write_entry)
    coordinator = write_entry.runtime_data

    await coordinator._write_lock.acquire()
    # Plain tasks: Home Assistant must not wait for them while unloading.
    waiting = [
        asyncio.ensure_future(coordinator.async_set_thermostat_mode(mode))
        for mode in ("eco", "heat", "nofrost", "eco")
    ]
    await asyncio.sleep(0)
    assert await hass.config_entries.async_unload(write_entry.entry_id)
    await hass.async_block_till_done()
    before = gateway.calls
    coordinator._write_lock.release()

    results = await asyncio.gather(*waiting, return_exceptions=True)
    assert [getattr(result, "translation_key", None) for result in results] == [
        "write_not_allowed"
    ] * 4
    assert gateway.writes == []
    assert gateway.calls == before


@pytest.mark.writes
async def test_permission_is_read_from_the_entry_before_every_write(
    hass: HomeAssistant, gateway: MockGateway, write_entry: MockConfigEntry
) -> None:
    """Withdrawing the permission counts at once, even before the reload."""
    await setup_entry(hass, write_entry)
    coordinator = write_entry.runtime_data
    update_entry(hass, write_entry, data={**write_entry.data, CONF_ALLOW_WRITE: False})
    with pytest.raises(HomeAssistantError) as err:
        await coordinator.async_set_gas_lock(True)
    assert err.value.translation_key == "write_not_allowed"
    assert gateway.writes == []


@pytest.mark.writes
async def test_permission_is_checked_again_at_every_step_of_a_write(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A write that is already under way stops where the permission ends."""
    await setup_entry(hass, write_entry)
    coordinator = write_entry.runtime_data
    client = coordinator.client

    # The client lost its permission while the request waited for its turn.
    await client._lock.acquire()
    waiting = asyncio.ensure_future(client.async_write("boiler", "heatingoff", "on"))
    await asyncio.sleep(0)
    client.revoke_write()
    client._lock.release()
    with pytest.raises(EmsEspWriteNotAllowedError):
        await waiting

    # The coordinator reports the refusal of the client as a missing permission.
    with pytest.raises(HomeAssistantError) as err:
        await coordinator._async_send("boiler", "heatingoff", "on")
    assert err.value.translation_key == "write_not_allowed"

    # The entry is unloaded while the values are read once more.
    refresh = coordinator.async_refresh

    async def _refresh_and_close() -> None:
        await refresh()
        coordinator.async_close()

    monkeypatch.setattr(coordinator, "async_refresh", _refresh_and_close)
    with pytest.raises(HomeAssistantError) as err:
        await coordinator.async_set_gas_lock(True)
    assert err.value.translation_key == "write_not_allowed"

    # And nothing is sent from there on.
    with pytest.raises(HomeAssistantError) as err:
        await coordinator._async_send("boiler", "heatingoff", "on")
    assert err.value.translation_key == "write_not_allowed"
    assert gateway.writes == []


@pytest.mark.writes
async def test_unloading_ends_a_legionella_release_without_writing(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    coordinator = write_entry.runtime_data
    await coordinator.async_legionella_boost(timedelta(hours=1))
    assert await hass.config_entries.async_unload(write_entry.entry_id)
    await hass.async_block_till_done()
    assert coordinator.boost_until is None
    await tick(hass, freezer, 2 * 3600)
    assert gateway.writes == [RELEASE]


# --- Legionella release cannot cycle the boiler ------------------------------------


async def _boost(hass: HomeAssistant, entity: str, duration: dict[str, int]) -> None:
    await hass.services.async_call(
        DOMAIN,
        SERVICE_LEGIONELLA_BOOST,
        {ATTR_ENTITY_ID: entity, "duration": duration},
        blocking=True,
    )


@pytest.mark.writes
@pytest.mark.parametrize(
    "duration", [{"seconds": 0}, {"minutes": 1}, {"minutes": MIN_BOOST_MINUTES - 1}]
)
async def test_legionella_release_has_a_minimum_duration(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    duration: dict[str, int],
) -> None:
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    switch = entity_id(hass, write_entry, "switch", "boiler", "gas_release")
    before = gateway.calls

    with pytest.raises(ServiceValidationError) as err:
        await _boost(hass, switch, duration)
    assert err.value.translation_key == "boost_too_short"
    assert err.value.translation_placeholders == {"minutes": str(MIN_BOOST_MINUTES)}
    assert gateway.writes == []
    assert gateway.calls == before
    assert write_entry.runtime_data.boost_until is None


@pytest.mark.writes
async def test_legionella_release_cannot_switch_the_boiler_in_quick_succession(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After a release locked the boiler again, the minimum lock time holds."""
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    switch = entity_id(hass, write_entry, "switch", "boiler", "gas_release")

    await _boost(hass, switch, {"minutes": MIN_BOOST_MINUTES})
    await tick(hass, freezer, MIN_BOOST_MINUTES * MINUTE)
    assert gateway.writes == [RELEASE, LOCK]
    assert hass.states.get(switch).state == STATE_OFF

    # The next release has to wait for the minimum lock time (30 minutes).
    for minutes in (1, 28):
        await tick(hass, freezer, minutes * MINUTE)
        with pytest.raises(ServiceValidationError) as err:
            await _boost(hass, switch, {"minutes": MIN_BOOST_MINUTES})
        assert err.value.translation_key == "min_lock_time_active"
    assert gateway.writes == [RELEASE, LOCK]

    await tick(hass, freezer, 1 * MINUTE)
    await _boost(hass, switch, {"minutes": MIN_BOOST_MINUTES})
    assert gateway.writes == [RELEASE, LOCK, RELEASE]
    assert hass.states.get(switch).state == STATE_ON


@pytest.mark.writes
async def test_lock_time_after_a_legionella_release_survives_a_restart(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    gateway.boiler["heatingoff"] = "on"
    await setup_entry(hass, write_entry)
    switch = entity_id(hass, write_entry, "switch", "boiler", "gas_release")
    await _boost(hass, switch, {"minutes": MIN_BOOST_MINUTES})
    await tick(hass, freezer, MIN_BOOST_MINUTES * MINUTE)
    assert gateway.writes == [RELEASE, LOCK]

    assert await hass.config_entries.async_unload(write_entry.entry_id)
    await hass.async_block_till_done()
    await setup_entry(hass, write_entry)
    await tick(hass, freezer, 5 * MINUTE)

    with pytest.raises(ServiceValidationError) as err:
        await _boost(hass, switch, {"minutes": MIN_BOOST_MINUTES})
    assert err.value.translation_key == "min_lock_time_active"
    assert gateway.writes == [RELEASE, LOCK]


@pytest.mark.writes
async def test_legionella_release_still_works_after_a_lock_by_hand(
    hass: HomeAssistant,
    gateway: MockGateway,
    write_entry: MockConfigEntry,
) -> None:
    """The weekly disinfection is not held up by an ordinary lock."""
    await setup_entry(hass, write_entry)
    switch = entity_id(hass, write_entry, "switch", "boiler", "gas_release")
    await hass.services.async_call(
        "switch", "turn_off", {ATTR_ENTITY_ID: switch}, blocking=True
    )
    await _boost(hass, switch, {"hours": 1})
    assert gateway.writes == [LOCK, RELEASE]
