"""Junkers EMS: a Junkers gas boiler behind an EMS-ESP gateway.

This version only reads from the gateway. It never sends a POST request.
"""

from __future__ import annotations

from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store

from .const import DEVICE_GATEWAY, DOMAIN, STORAGE_VERSION
from .coordinator import JunkersEmsConfigEntry, JunkersEmsCoordinator
from .entity import gateway_device_kwargs

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: JunkersEmsConfigEntry) -> bool:
    """Set up a gateway from a config entry.

    Nothing is written to the gateway here: the first refresh only reads and
    the entities take over whatever state the gateway reports.
    """
    coordinator = JunkersEmsCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    # Register the gateway first so boiler and thermostat can refer to it.
    gateway = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, **gateway_device_kwargs(coordinator)
    )
    coordinator.gateway_device_id = gateway.id

    async def _save_on_stop(_: Event) -> None:
        """Write the history when Home Assistant shuts down."""
        await coordinator.async_save()

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _save_on_stop)
    )

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: JunkersEmsConfigEntry) -> bool:
    """Unload a config entry and keep the history of the derived figures."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: JunkersEmsConfigEntry) -> None:
    """Delete the stored history when the entry is removed."""
    store: Store[dict[str, Any]] = Store(
        hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
    )
    await store.async_remove()


__all__ = ["DEVICE_GATEWAY", "DOMAIN", "PLATFORMS"]
