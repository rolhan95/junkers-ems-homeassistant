"""Client for the EMS-ESP REST API.

Reading uses GET requests. The only writing request is the POST in
:meth:`EmsEspClient.async_write`, and that method refuses to send anything
unless the client was created with ``allow_write=True``.

The gateway is not trusted: its answers are read up to a fixed size only,
redirects are not followed, and its texts are cleaned before they are used.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from aiohttp import ClientError, ClientResponse, ClientSession

from .const import (
    BUSY_RETRIES,
    BUSY_RETRY_DELAY,
    MAX_ERROR_TEXT_LENGTH,
    MAX_RESPONSE_BYTES,
    REQUEST_TIMEOUT,
)
from .parsing import clean_text

HTTPS_PREFIX = "https://"
_READ_CHUNK = 16 * 1024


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

    Accepts things like ``http://ems-esp.local/`` or `` 192.168.1.5 ``. An
    address entered with ``https://`` keeps that prefix: it is then requested
    encrypted, and never silently over plain HTTP.
    """
    host = value.strip()
    prefix = ""
    if host.lower().startswith(HTTPS_PREFIX):
        prefix = HTTPS_PREFIX
        host = host[len(HTTPS_PREFIX) :]
    elif host.lower().startswith("http://"):
        host = host[len("http://") :]
    host = host.split("/", 1)[0]
    return prefix + host.rstrip(".").lower()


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
        # The token is only sent with a read once the gateway asked for it.
        self._token_for_reads = False
        # EMS-ESP answers one GET at a time: never send two at once.
        self._lock = asyncio.Lock()

    @property
    def base_url(self) -> str:
        """Return the base URL of the gateway web interface."""
        if self.host.startswith(HTTPS_PREFIX):
            return self.host
        return f"http://{self.host}"

    @property
    def encrypted(self) -> bool:
        """Return True if the gateway is requested over HTTPS."""
        return self.host.startswith(HTTPS_PREFIX)

    def revoke_write(self) -> None:
        """Take the write permission away for good (entry unloaded)."""
        self._allow_write = False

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
            # Asked again: the permission can be withdrawn while waiting.
            if not self._allow_write:
                raise EmsEspWriteNotAllowedError(
                    f"Write access is not allowed, /api/{device_type}/{name} not sent"
                )
            await self._async_request("POST", f"{device_type}/{name}", {"value": value})

    async def _async_get(self, path: str) -> dict[str, Any]:
        """Issue a GET request and return the decoded JSON object."""
        async with self._lock:
            try:
                payload = await self._async_request(
                    "GET", path, with_token=self._token_for_reads
                )
            except EmsEspAuthError:
                if self._token is None or self._token_for_reads:
                    raise
                # This gateway wants the token for reading as well.
                payload = await self._async_request("GET", path, with_token=True)
                self._token_for_reads = True

        # Some builds wrap the object in a single-element list.
        if isinstance(payload, list) and len(payload) == 1:
            payload = payload[0]
        if not isinstance(payload, dict):
            raise EmsEspResponseError(f"Response of /api/{path} is not a JSON object")
        return payload

    async def _async_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        with_token: bool = True,
    ) -> Any:
        """Send one request and return the decoded answer.

        The caller holds the lock: EMS-ESP answers one request at a time.
        """
        url = f"{self.base_url}/api/{path}"
        # No compression: the size limit must hold for what is kept in memory.
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if self._token and with_token:
            headers["Authorization"] = f"Bearer {self._token}"
        writing = method != "GET"

        attempt = 0
        while True:
            payload: Any = None
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    # EMS-ESP never redirects: a redirect is not followed.
                    if writing:
                        response = await self._session.post(
                            url,
                            headers=headers,
                            json=body,
                            allow_redirects=False,
                            auto_decompress=False,
                        )
                    else:
                        response = await self._session.get(
                            url,
                            headers=headers,
                            allow_redirects=False,
                            auto_decompress=False,
                        )
                    status = response.status
                    if status == 429 and attempt < BUSY_RETRIES:
                        # The gateway did not process the request: try again.
                        response.release()
                        attempt += 1
                        await asyncio.sleep(BUSY_RETRY_DELAY)
                        continue
                    if status == 200 or (status == 400 and writing):
                        raw = await self._async_read_body(response, path)
                        try:
                            payload = json.loads(raw) if raw.strip() else None
                        except (ValueError, RecursionError) as err:
                            if status == 200 and not writing:
                                raise EmsEspResponseError(
                                    f"Response of /api/{path} is not valid JSON"
                                ) from err
                    else:
                        # Nothing of this answer is needed: drop it unread.
                        response.close()
            except TimeoutError as err:
                raise EmsEspConnectionError(
                    f"Timeout while requesting /api/{path}"
                ) from err
            except ClientError as err:
                reason = clean_text(str(err), MAX_ERROR_TEXT_LENGTH)
                raise EmsEspConnectionError(
                    f"Error while requesting /api/{path}: {reason}"
                ) from err
            break

        self._raise_for_status(status, path, writing, payload)
        if payload is None and not writing:
            raise EmsEspResponseError(f"Response of /api/{path} is empty")
        return payload

    @staticmethod
    def _raise_for_status(status: int, path: str, writing: bool, payload: Any) -> None:
        """Turn every answer but a plain success into the matching error."""
        if status in (401, 403):
            raise EmsEspAuthError(f"Gateway rejected /api/{path} with HTTP {status}")
        if status == 404:
            raise EmsEspNotFoundError(f"/api/{path} does not exist on the gateway")
        if status == 429:
            raise EmsEspBusyError(f"Gateway is busy (HTTP 429) on /api/{path}")
        if status == 400 and writing:
            message = payload.get("message") if isinstance(payload, dict) else None
            reason = (
                clean_text(message, MAX_ERROR_TEXT_LENGTH)
                if isinstance(message, str)
                else ""
            )
            raise EmsEspCommandError(reason or "command failed")
        if status != 200:
            raise EmsEspResponseError(
                f"Gateway answered /api/{path} with HTTP {status}"
            )

    @staticmethod
    async def _async_read_body(response: ClientResponse, path: str) -> bytes:
        """Read the body of an answer, at most ``MAX_RESPONSE_BYTES``."""
        encoding = response.headers.get("Content-Encoding", "").strip().lower()
        if encoding not in ("", "identity"):
            response.close()
            raise EmsEspResponseError(
                f"Response of /api/{path} is compressed, which was not asked for"
            )
        announced = response.headers.get("Content-Length", "")
        if announced.isdigit() and int(announced) > MAX_RESPONSE_BYTES:
            response.close()
            raise EmsEspResponseError(f"Response of /api/{path} is too large")

        stream = response.content
        chunks: list[bytes] = []
        size = 0
        while chunk := await stream.read(_READ_CHUNK):
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                response.close()
                raise EmsEspResponseError(f"Response of /api/{path} is too large")
            chunks.append(chunk)
        response.release()
        return b"".join(chunks)
