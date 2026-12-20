"""Read-only client for the EMS-ESP REST API.

This client only issues GET requests. Writing to the gateway is deliberately
not implemented in this version of the integration.
"""

from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import ClientError, ClientSession

from .const import BUSY_RETRIES, BUSY_RETRY_DELAY, REQUEST_TIMEOUT


class EmsEspError(Exception):
    """Base error for the EMS-ESP API."""


class EmsEspConnectionError(EmsEspError):
    """The gateway could not be reached or did not answer in time."""


class EmsEspBusyError(EmsEspConnectionError):
    """The gateway is answering another request (HTTP 429)."""


class EmsEspAuthError(EmsEspError):
    """The gateway rejected the request (missing or invalid token)."""


class EmsEspNotFoundError(EmsEspError):
    """The requested device or value does not exist on the gateway."""


class EmsEspResponseError(EmsEspError):
    """The gateway answered with something that is not valid EMS-ESP data."""


def normalize_host(value: str) -> str:
    """Reduce user input to ``host`` or ``host:port``.

    Accepts things like ``http://ems-esp.local/`` or `` 192.168.1.5 ``.
    """
    host = value.strip()
    for scheme in ("http://", "https://"):
        if host.lower().startswith(scheme):
            host = host[len(scheme) :]
    host = host.split("/", 1)[0]
    return host.rstrip(".").lower()


class EmsEspClient:
    """Minimal async client for the EMS-ESP REST API (GET only)."""

    def __init__(
        self, session: ClientSession, host: str, token: str | None = None
    ) -> None:
        """Initialize the client."""
        self._session = session
        self.host = host
        self._token = token or None
        # EMS-ESP answers one GET at a time: never send two at once.
        self._lock = asyncio.Lock()

    @property
    def base_url(self) -> str:
        """Return the base URL of the gateway web interface."""
        return f"http://{self.host}"

    async def async_get_system(self) -> dict[str, Any]:
        """Return the system information (``/api/system``)."""
        data = await self._async_get("system")
        if "system" not in data or not isinstance(data["system"], dict):
            raise EmsEspResponseError("Response of /api/system has no 'system' object")
        return data

    async def async_get_device(self, device_type: str) -> dict[str, Any]:
        """Return all values of an EMS device (``/api/<device_type>``)."""
        return await self._async_get(device_type)

    async def async_get_device_entities(self, device_type: str) -> dict[str, Any]:
        """Return the entity metadata of a device (``/api/<device_type>/entities``)."""
        return await self._async_get(f"{device_type}/entities")

    async def _async_get(self, path: str) -> dict[str, Any]:
        """Issue a GET request and return the decoded JSON object."""
        async with self._lock:
            return await self._async_get_unlocked(path)

    async def _async_get_unlocked(self, path: str) -> dict[str, Any]:
        """Issue a GET request without waiting for other requests."""
        url = f"{self.base_url}/api/{path}"
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        attempt = 0
        while True:
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    response = await self._session.get(url, headers=headers)
                    status = response.status
                    if status == 429 and attempt < BUSY_RETRIES:
                        # EMS-ESP answers one GET at a time.
                        response.release()
                        attempt += 1
                        await asyncio.sleep(BUSY_RETRY_DELAY)
                        continue
                    if status == 200:
                        try:
                            payload = await response.json(content_type=None)
                        except ValueError as err:
                            raise EmsEspResponseError(
                                f"Response of /api/{path} is not valid JSON"
                            ) from err
                    else:
                        payload = None
                        response.release()
            except TimeoutError as err:
                raise EmsEspConnectionError(
                    f"Timeout while requesting /api/{path}"
                ) from err
            except ClientError as err:
                raise EmsEspConnectionError(
                    f"Error while requesting /api/{path}: {err}"
                ) from err
            break

        if status in (401, 403):
            raise EmsEspAuthError(f"Gateway rejected /api/{path} with HTTP {status}")
        if status == 404:
            raise EmsEspNotFoundError(f"/api/{path} does not exist on the gateway")
        if status == 429:
            raise EmsEspBusyError(f"Gateway is busy (HTTP 429) on /api/{path}")
        if status != 200:
            raise EmsEspResponseError(
                f"Gateway answered /api/{path} with HTTP {status}"
            )

        # Some builds wrap the object in a single-element list.
        if isinstance(payload, list) and len(payload) == 1:
            payload = payload[0]
        if not isinstance(payload, dict):
            raise EmsEspResponseError(f"Response of /api/{path} is not a JSON object")
        return payload
