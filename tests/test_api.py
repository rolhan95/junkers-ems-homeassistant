"""Tests for the read-only API client."""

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
    EmsEspConnectionError,
    EmsEspNotFoundError,
    EmsEspResponseError,
    normalize_host,
)

from .conftest import BASE, BOILER, HOST, SYSTEM


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("ems-esp.local", "ems-esp.local"),
        (" http://EMS-ESP.local/ ", "ems-esp.local"),
        ("https://192.168.1.50/api/system", "192.168.1.50"),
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
    aioclient_mock.get(f"{BASE}/system", json=SYSTEM)
    await _client(hass, "secret-token").async_get_system()
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == "Bearer secret-token"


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


def test_client_cannot_write() -> None:
    """This version must not contain any way to write to the gateway."""
    public = {name for name in dir(EmsEspClient) if not name.startswith("_")}
    assert public == {
        "async_get_device",
        "async_get_device_entities",
        "async_get_system",
        "base_url",
    }
