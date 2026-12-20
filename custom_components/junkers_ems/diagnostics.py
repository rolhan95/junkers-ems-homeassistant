"""Diagnostics: a raw dump of everything the gateway reports."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .api import EmsEspError
from .const import MAX_DIAGNOSTIC_DEVICES
from .coordinator import JunkersEmsConfigEntry
from .parsing import parse_device_type

TO_REDACT = {
    CONF_HOST,
    CONF_TOKEN,
    "hostname",
    "ssid",
    "BSSID",
    "localIP",
    "gatewayIP",
    "subnetMask",
    "syslogIP",
    "CORSOrigin",
    "clientID",
    "server",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: JunkersEmsConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    All devices the gateway lists are read once more, one after the other,
    including the entity metadata (limits, writeable flag).
    """
    coordinator = entry.runtime_data
    client = coordinator.client

    system: dict[str, Any]
    try:
        system = await client.async_get_system()
    except EmsEspError as err:
        # Only the kind of error: its text can contain the address.
        system = {"error": type(err).__name__}

    # The list comes from the gateway: only plain type names, each once, and
    # no more than a real gateway can have.
    reported = system.get("devices")
    found: dict[str, None] = {}
    for device in reported if isinstance(reported, list) else []:
        if len(found) >= MAX_DIAGNOSTIC_DEVICES:
            break
        if isinstance(device, dict) and (
            device_type := parse_device_type(device.get("type"))
        ):
            found[device_type] = None
    device_types = list(found)

    devices: dict[str, Any] = {}
    for device_type in device_types:
        dump: dict[str, Any] = {}
        for name, fetch in (
            ("values", client.async_get_device),
            ("entities", client.async_get_device_entities),
        ):
            try:
                dump[name] = await fetch(device_type)
            except EmsEspError as err:
                dump[name] = {"error": type(err).__name__}
        devices[device_type] = dump

    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "failures": coordinator.failures,
            "update_interval": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
        },
        "gateway": {
            "system": async_redact_data(system, TO_REDACT),
            "devices": devices,
        },
        "derived": dict(coordinator.data.derived) if coordinator.data else None,
        "control": {
            "allow_write": coordinator.allow_write,
            "gas_lock": coordinator.release_guard.as_dict(),
            "legionella_release_until": (
                coordinator.boost_until.isoformat() if coordinator.boost_until else None
            ),
        },
    }
