"""Tests for the API client."""

from __future__ import annotations

from aiohttp import ClientConnectionError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.junkers_ems import api
from custom_components.junkers_ems.api import (
    EmsEspAuthError,
    EmsEspClient,
    EmsEspCommandError,
    EmsEspConnectionError,
    EmsEspNotFoundError,
    EmsEspResponseError,
    EmsEspWriteNotAllowedError,
    normalize_host,
)

from .conftest import BASE, BOILER, HOST, SYSTEM, TOKEN, MockGateway


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("ems-esp.local", "ems-esp.local"),
        (" http://EMS-ESP.local/ ", "ems-esp.local"),
        ("http://192.168.1.50/api/system", "192.168.1.50"),
        # An address entered with https stays encrypted.
        ("https://192.168.1.50/api/system", "https://192.168.1.50"),
        (" HTTPS://EMS-ESP.example.org:8443/ ", "https://ems-esp.example.org:8443"),
        ("192.168.1.50:8080", "192.168.1.50:8080"),
        ("ems-esp.local.", "ems-esp.local"),
    ],
)
def test_normalize_host(value: str, expected: str) -> None:
    assert normalize_host(value) == expected


def _client(hass: HomeAssistant, token: str | None = None) -> EmsEspClient:
    return EmsEspClient(async_get_clientsession(hass), HOST, token)


async def test_get_system_and_device(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/system", json=SYSTEM)
    aioclient_mock.get(f"{BASE}/boiler", json=[BOILER])  # wrapped in a list

    client = _client(hass)
    assert (await client.async_get_system())["system"]["version"] == "3.9.1"
    assert (await client.async_get_device("boiler"))["curflowtemp"] == 52.3
    assert client.base_url == f"http://{HOST}"
    # Without a token no Authorization header is sent.
    assert "Authorization" not in aioclient_mock.mock_calls[0][3]


async def test_token_is_sent_as_bearer(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A gateway that asks for the token when reading gets it from then on."""
    answers = iter([401, 200, 200])

    async def _answer(method: str, url: object, data: object) -> object:
        status = next(answers)
        return AiohttpClientMockResponse(
            method, url, status=status, json=SYSTEM if status == 200 else None
        )

    aioclient_mock.get(f"{BASE}/system", side_effect=_answer)
    client = _client(hass, "secret-token")
    await client.async_get_system()
    await client.async_get_system()
    sent = [call[3].get("Authorization") for call in aioclient_mock.mock_calls]
    assert sent == [None, "Bearer secret-token", "Bearer secret-token"]


async def test_token_is_not_sent_when_reading_needs_none(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The token stays at home as long as the gateway answers without it."""
    aioclient_mock.get(f"{BASE}/system", json=SYSTEM)
    client = _client(hass, "secret-token")
    await client.async_get_system()
    await client.async_get_system()
    assert all("Authorization" not in call[3] for call in aioclient_mock.mock_calls)


async def test_rejected_token_is_not_tried_twice(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/system", status=401)
    client = _client(hass, "secret-token")
    with pytest.raises(EmsEspAuthError):
        await client.async_get_system()
    assert aioclient_mock.call_count == 2
    # Without a token there is nothing to try again with.
    aioclient_mock.mock_calls.clear()
    with pytest.raises(EmsEspAuthError):
        await _client(hass).async_get_system()
    assert aioclient_mock.call_count == 1


async def test_https_address_is_requested_encrypted(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get("https://ems-esp.example.org/api/system", json=SYSTEM)
    client = EmsEspClient(
        async_get_clientsession(hass), normalize_host("https://EMS-ESP.example.org/")
    )
    assert client.encrypted
    assert client.base_url == "https://ems-esp.example.org"
    assert (await client.async_get_system())["system"]["version"] == "3.9.1"
    assert not _client(hass).encrypted


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, EmsEspAuthError),
        (403, EmsEspAuthError),
        (404, EmsEspNotFoundError),
        (400, EmsEspResponseError),
        (500, EmsEspResponseError),
    ],
)
async def test_http_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    error: type[Exception],
) -> None:
    aioclient_mock.get(f"{BASE}/boiler", status=status, json={"message": "x"})
    with pytest.raises(error):
        await _client(hass).async_get_device("boiler")


async def test_connection_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/system", exc=TimeoutError())
    with pytest.raises(EmsEspConnectionError):
        await _client(hass).async_get_system()

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/system", exc=ClientConnectionError("refused"))
    with pytest.raises(EmsEspConnectionError):
        await _client(hass).async_get_system()


async def test_invalid_answers(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/system", text="<html>not ems-esp</html>")
    with pytest.raises(EmsEspResponseError):
        await _client(hass).async_get_system()

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/system", json={"hello": "world"})
    with pytest.raises(EmsEspResponseError):
        await _client(hass).async_get_system()

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/boiler", json=[1, 2, 3])
    with pytest.raises(EmsEspResponseError):
        await _client(hass).async_get_device("boiler")


async def test_busy_gateway_is_retried(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api, "BUSY_RETRY_DELAY", 0)
    answers = [429, 429, 200]

    async def _answer(method, url, data):
        status = answers.pop(0)
        return AiohttpClientMockResponse(method, url, status=status, json=SYSTEM)

    aioclient_mock.get(f"{BASE}/system", side_effect=_answer)
    assert "system" in await _client(hass).async_get_system()
    assert len(aioclient_mock.mock_calls) == 3


async def test_busy_gateway_gives_up(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api, "BUSY_RETRY_DELAY", 0)
    aioclient_mock.get(f"{BASE}/system", status=429)
    with pytest.raises(EmsEspConnectionError):
        await _client(hass).async_get_system()
    assert len(aioclient_mock.mock_calls) == api.BUSY_RETRIES + 1


def test_public_api_of_the_client() -> None:
    """Writing is possible through exactly one method."""
    public = {name for name in dir(EmsEspClient) if not name.startswith("_")}
    assert public == {
        "async_get_device",
        "async_get_device_entities",
        "async_get_system",
        "async_write",
        "base_url",
        "encrypted",
        "revoke_write",
    }


async def test_client_without_permission_sends_nothing(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    """Without ``allow_write`` the client refuses before any request."""
    client = EmsEspClient(async_get_clientsession(hass), HOST, TOKEN)
    with pytest.raises(EmsEspWriteNotAllowedError):
        await client.async_write("boiler", "heatingoff", "on")
    assert gateway.writes == []
    assert gateway.calls == 0


def _writer(hass: HomeAssistant, token: str | None = TOKEN) -> EmsEspClient:
    return EmsEspClient(async_get_clientsession(hass), HOST, token, allow_write=True)


@pytest.mark.writes
async def test_write_sends_value_and_token(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    await _writer(hass).async_write("boiler", "heatingoff", "on")
    await _writer(hass, None).async_write("boiler", "heatingtemp", 60)
    assert gateway.writes == [
        ("boiler/heatingoff", "on", f"Bearer {TOKEN}"),
        ("boiler/heatingtemp", 60, None),
    ]


@pytest.mark.writes
@pytest.mark.parametrize(
    ("status", "error"),
    [
        (400, EmsEspCommandError),
        (401, EmsEspAuthError),
        (404, EmsEspNotFoundError),
        (500, EmsEspResponseError),
    ],
)
async def test_write_errors(
    hass: HomeAssistant, gateway: MockGateway, status: int, error: type[Exception]
) -> None:
    gateway.write_status = status
    with pytest.raises(error):
        await _writer(hass).async_write("boiler", "heatingoff", "on")


@pytest.mark.writes
async def test_write_rejection_carries_the_message_of_the_gateway(
    hass: HomeAssistant, gateway: MockGateway
) -> None:
    gateway.write_status = 400
    with pytest.raises(EmsEspCommandError, match="heatingoff"):
        await _writer(hass).async_write("boiler", "heatingoff", "on")


@pytest.mark.writes
async def test_write_without_answer(hass: HomeAssistant, gateway: MockGateway) -> None:
    gateway.offline = True
    with pytest.raises(EmsEspConnectionError):
        await _writer(hass).async_write("boiler", "heatingoff", "on")


@pytest.mark.writes
async def test_write_is_repeated_while_the_gateway_is_busy(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api, "BUSY_RETRY_DELAY", 0)
    aioclient_mock.post(f"{BASE}/boiler/heatingoff", status=429)
    with pytest.raises(EmsEspConnectionError):
        await _writer(hass).async_write("boiler", "heatingoff", "on")
    assert len(aioclient_mock.mock_calls) == api.BUSY_RETRIES + 1
