"""Shared fixtures and mocked gateway answers."""

from __future__ import annotations

from collections.abc import Generator
import copy
from datetime import timedelta
import re
import sys
from typing import Any

import pytest

if sys.platform == "win32":  # pragma: no cover - local development on Windows only
    # On Windows the asyncio event loop needs real sockets (socketpair). In CI
    # (Linux) the socket block of the Home Assistant test plugin stays active.
    import pytest_socket

    pytest_socket.disable_socket = lambda *a, **k: None

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_HOST, CONF_SCAN_INTERVAL, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.junkers_ems.const import CONF_ALLOW_WRITE, DOMAIN

HOST = "192.168.1.50"
TOKEN = "test-token"
BASE = f"http://{HOST}/api"

SYSTEM: dict[str, Any] = {
    "system": {
        "version": "3.9.1",
        "uptime": "000+01:02:03.000",
        "uptimeSec": 3723,
        "model": "Gateway E32 V2",
        "txpause": False,
    },
    "network": {"network": "Ethernet", "hostname": "ems-esp", "enableMDNS": True},
    "bus": {
        "busStatus": "connected",
        "busProtocol": "HT3",
        "busRxLineQuality": 100,
        "busTxLineQuality": 98,
    },
    "settings": {
        "txMode": 3,
        "noTokenApi": False,
        "readonlyMode": False,
        "fahrenheit": False,
        "boolFormat": 1,
        "enumFormat": 1,
        "forceHeatingOff": False,
    },
    "devices": [
        {
            "type": "boiler",
            "name": "Condens, Logamax/Logomatic, Cerapur Top, Greenstar, Generic HT3",
            "deviceID": "0x08",
            "productID": 95,
            "brand": "Junkers",
            "version": "23.04",
            "entities": 60,
        },
        {
            "type": "thermostat",
            "name": "FW200",
            "deviceID": "0x10",
            "productID": 106,
            "brand": "Junkers",
            "version": "12.14",
            "entities": 40,
        },
        {
            "type": "mixer",
            "name": "IPM",
            "deviceID": "0x20",
            "productID": 100,
            "brand": "Junkers",
            "version": "20.05",
            "entities": 3,
        },
    ],
}

BOILER: dict[str, Any] = {
    "heatingoff": "off",
    "heatingactive": "on",
    "tapwateractive": "off",
    "selflowtemp": 55,
    "heatingpumpmod": 80,
    "curflowtemp": 52.3,
    "rettemp": 41.7,
    "syspress": 1.6,
    "burngas": "on",
    "flamecurr": 31.2,
    "fanwork": "on",
    "ignwork": "off",
    "heatingactivated": "on",
    "heatingtemp": 75,
    "heatingpump": "on",
    "selburnpow": 100,
    "curburnpow": 43,
    "burnstarts": 12345,
    "burnworkmin": 456789,
    "heatworkmin": 400000,
    "heatstarts": 10000,
    "ubauptime": 3940268,
    "lastcode": "EA(227) 12.11.2026 08:15",
    "servicecode": "-H",
    "servicecodenumber": 200,
    "dhw": {
        "seltemp": 55,
        "curtemp": 48.9,
        "storagetemp1": 48.9,
        "activated": "on",
        "disinfecting": "off",
        "3wayvalve": "off",
        "starts": 2345,
        "workm": 56789,
    },
}

THERMOSTAT: dict[str, Any] = {
    "errorcode": "",
    "datetime": "20.12.2026 10:15",
    "hc1": {
        "seltemp": 21,
        "currtemp": 20.4,
        "mode": "auto",
        "modetype": "heat",
        "heattemp": 21,
        "ecotemp": 17,
        "nofrosttemp": 5,
        "program": "prog a",
        "targetflowtemp": 55,
        "maxflowtemp": 75,
        "minflowtemp": 25,
        "designtemp": 70,
        "summertemp": 18,
        "heatingtype": "radiator",
        "controlmode": "unmixed",
    },
    "dhw": {"charge": "off"},
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow custom integrations in all tests."""
    return


@pytest.fixture(autouse=True)
def _no_real_network(mock_async_zeroconf: Any) -> None:
    """Tests must never announce or open anything on the real network."""
    return


@pytest.fixture(autouse=True)
def _only_expected_requests(
    request: pytest.FixtureRequest, aioclient_mock: AiohttpClientMocker
) -> Generator[None]:
    """No test may send anything but GET, unless it is marked with ``writes``."""
    seen: list[Any] = []
    original = aioclient_mock.clear_requests

    def _clear() -> None:
        # Re-registering answers must not hide the requests made so far.
        seen.extend(aioclient_mock.mock_calls)
        original()

    aioclient_mock.clear_requests = _clear
    yield
    seen.extend(aioclient_mock.mock_calls)
    methods = {str(call[0]).upper() for call in seen}
    allowed = {"GET", "POST"} if request.node.get_closest_marker("writes") else {"GET"}
    assert methods <= allowed, f"Unexpected HTTP methods: {methods}"


class MockGateway:
    """Mocked EMS-ESP gateway. Its answers follow the attributes below."""

    def __init__(self, aioclient_mock: AiohttpClientMocker) -> None:
        self._mock = aioclient_mock
        self.system: dict[str, Any] | None = copy.deepcopy(SYSTEM)
        self.boiler: dict[str, Any] | None = copy.deepcopy(BOILER)
        self.thermostat: dict[str, Any] | None = copy.deepcopy(THERMOSTAT)
        self.status = 200
        self.offline = False
        # Writing
        self.writes: list[tuple[str, Any, str | None]] = []
        self.write_status = 200
        self.write_offline = False
        self.apply_writes = True
        self.requests = 0
        self.apply()

    def apply(self) -> None:
        """Register the answers (they always reflect the current attributes)."""
        self._mock.clear_requests()
        api = re.compile(rf"^{re.escape(BASE)}/.+$")
        self._mock.get(api, side_effect=self._get)
        self._mock.post(api, side_effect=self._post)

    async def _get(self, method: str, url: Any, data: Any) -> Any:
        self.requests += 1
        path = url.path.removeprefix("/api/")
        if self.offline:
            return AiohttpClientMockResponse(method, url, exc=TimeoutError())
        if self.status != 200:
            return AiohttpClientMockResponse(method, url, status=self.status)
        if path.endswith("/entities"):
            return AiohttpClientMockResponse(
                method, url, json={"example": {"name": "example", "writeable": False}}
            )
        payload = {
            "system": self.system,
            "boiler": self.boiler,
            "thermostat": self.thermostat,
        }.get(path)
        if payload is None:
            return AiohttpClientMockResponse(
                method, url, status=404, json={"message": "no values"}
            )
        return AiohttpClientMockResponse(method, url, json=copy.deepcopy(payload))

    async def _post(self, method: str, url: Any, data: Any) -> Any:
        self.requests += 1
        path = url.path.removeprefix("/api/")
        headers = self._mock.mock_calls[-1][3] or {}
        value = data.get("value") if isinstance(data, dict) else None
        self.writes.append((path, value, headers.get("Authorization")))
        if self.offline or self.write_offline:
            return AiohttpClientMockResponse(method, url, exc=TimeoutError())
        if self.write_status != 200:
            return AiohttpClientMockResponse(
                method,
                url,
                status=self.write_status,
                json={"message": f"Command {path}: {value} failed (Error)"},
            )
        if self.apply_writes:
            if path == "boiler/heatingoff":
                self.boiler["heatingoff"] = value
            elif path == "boiler/heatingtemp":
                self.boiler["heatingtemp"] = value
            elif path == "thermostat/hc1/mode":
                self.thermostat["hc1"]["mode"] = value
        return AiohttpClientMockResponse(method, url, json={"message": "OK"})

    @property
    def calls(self) -> int:
        """Return the number of requests so far."""
        return self.requests


@pytest.fixture
def gateway(aioclient_mock: AiohttpClientMocker) -> MockGateway:
    """Return a mocked gateway that answers like EMS-ESP 3.9.1."""
    return MockGateway(aioclient_mock)


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    """Return a read-only config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Junkers EMS ({HOST})",
        unique_id="ems-esp",
        data={CONF_HOST: HOST, CONF_ALLOW_WRITE: False},
        options={CONF_SCAN_INTERVAL: 30},
    )


@pytest.fixture
def write_entry() -> MockConfigEntry:
    """Return a config entry with write access and an access token."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Junkers EMS ({HOST})",
        unique_id="ems-esp",
        data={CONF_HOST: HOST, CONF_ALLOW_WRITE: True, CONF_TOKEN: TOKEN},
        options={CONF_SCAN_INTERVAL: 30},
    )


async def tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    """Move the clock forward and let the scheduled refresh run."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    # The scheduled refresh runs as a background task.
    await hass.async_block_till_done(wait_background_tasks=True)


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add the entry and wait until it is set up."""
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def update_entry(hass: HomeAssistant, entry: MockConfigEntry, **changes: Any) -> None:
    """Change data or options of an entry, adding it first if necessary."""
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, **changes)


def entity_id(
    hass: HomeAssistant, entry: MockConfigEntry, platform: str, device: str, key: str
) -> str:
    """Return the entity id that belongs to a value of the integration."""
    found = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{entry.entry_id}_{device}_{key}"
    )
    assert found, f"No entity for {device}/{key}"
    return found
