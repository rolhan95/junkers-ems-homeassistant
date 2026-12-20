"""Client for the EMS-ESP REST API.

Reading uses GET requests. The only writing request is the POST in
:meth:`EmsEspClient.async_write`, and that method refuses to send anything
unless the client was created with ``allow_write=True``.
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


class EmsEspCommandError(EmsEspError):
    """The gateway refused a write command (unknown value, read-only entity)."""


class EmsEspWriteNotAllowedError(EmsEspError):
    """Writing was requested although write access is not allowed."""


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
    """Minimal async client for the EMS-ESP REST API."""

    def __init__(
        self,
        session: ClientSession,
        host: str,
        token: str | None = None,
        *,
        allow_write: bool = False,
    ) -> None:
        """Initialize the client. Without ``allow_write`` it can only read."""
        self._session = session
        self.host = host
        self._token = token or None
        self._allow_write = allow_write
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

    async def async_write(
        self, device_type: str, name: str, value: str | float
    ) -> None:
        """Set a value of an EMS device (``POST /api/<device_type>/<name>``).

        This is the only place of the integration that writes to the gateway.
        """
        if not self._allow_write:
            raise EmsEspWriteNotAllowedError(
                f"Write access is not allowed, /api/{device_type}/{name} not sent"
            )
        async with self._lock:
            await self._async_request("POST", f"{device_type}/{name}", {"value": value})

    async def _async_get(self, path: str) -> dict[str, Any]:
        """Issue a GET request and return the decoded JSON object."""
        async with self._lock:
            payload = await self._async_request("GET", path)

        # Some builds wrap the object in a single-element list.
        if isinstance(payload, list) and len(payload) == 1:
            payload = payload[0]
        if not isinstance(payload, dict):
            raise EmsEspResponseError(f"Response of /api/{path} is not a JSON object")
        return payload

    async def _async_request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        """Send one request and return the decoded answer.

        The caller holds the lock: EMS-ESP answers one request at a time.
        """
        url = f"{self.base_url}/api/{path}"
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        writing = method != "GET"

        attempt = 0
        while True:
            payload: Any = None
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    if writing:
                        response = await self._session.post(
                            url, headers=headers, json=body
                        )
                    else:
                        response = await self._session.get(url, headers=headers)
                    status = response.status
                    if status == 429 and attempt < BUSY_RETRIES:
                        # The gateway did not process the request: try again.
                        response.release()
                        attempt += 1
                        await asyncio.sleep(BUSY_RETRY_DELAY)
                        continue
                    if status in (200, 400):
                        try:
                            payload = await response.json(content_type=None)
                        except ValueError as err:
                            if status == 200 and not writing:
                                raise EmsEspResponseError(
                                    f"Response of /api/{path} is not valid JSON"
                                ) from err
                    else:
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
        if status == 400 and writing:
            message = payload.get("message") if isinstance(payload, dict) else None
            raise EmsEspCommandError(str(message or "command failed"))
        if status != 200:
            raise EmsEspResponseError(
                f"Gateway answered /api/{path} with HTTP {status}"
            )
        return payload
