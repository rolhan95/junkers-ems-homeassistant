"""Junkers EMS: a Junkers gas boiler behind an EMS-ESP gateway.

Without "allow write access" the integration only reads: it has no writing
entities and never sends a POST request. With it, the gas release, the flow
temperature limit and the operating mode of the controller can be set.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    service,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from .const import (
    ATTR_DURATION,
    DOMAIN,
    MAX_BOOST_HOURS,
    SERVICE_LEGIONELLA_BOOST,
    STORAGE_VERSION,
)
from .coordinator import (
    GAS_LOCK_INEFFECTIVE,
    GAS_RELEASE_CHANGEABLE_FROM,
    JunkersEmsConfigEntry,
    JunkersEmsCoordinator,
)
from .entity import gateway_device_kwargs

READ_PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]
WRITE_PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SELECT, Platform.SWITCH]

# Entities of the reading platforms that only exist with write access
WRITE_ONLY_KEYS = (GAS_RELEASE_CHANGEABLE_FROM, GAS_LOCK_INEFFECTIVE)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def platforms(allow_write: bool) -> list[Platform]:
    """Return the platforms to load: writing ones only with the permission."""
    return READ_PLATFORMS + WRITE_PLATFORMS if allow_write else list(READ_PLATFORMS)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the service of the integration."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_LEGIONELLA_BOOST,
        entity_domain=Platform.SWITCH,
        schema={
            vol.Required(ATTR_DURATION): vol.All(
                cv.positive_time_period,
                # The lower limit is checked by the coordinator, which answers
                # with a message that says what to do.
                vol.Range(max=timedelta(hours=MAX_BOOST_HOURS)),
            )
        },
        func="async_legionella_boost",
    )
    return True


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

    if not coordinator.allow_write:
        _remove_writing_entities(hass, entry)

    async def _save_on_stop(_: Event) -> None:
        """Write the history when Home Assistant shuts down."""
        await coordinator.async_save()

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _save_on_stop)
    )
    # Nothing is written once the entry is unloaded: a legionella release
    # ends there, and calls that still wait for their turn send nothing.
    entry.async_on_unload(coordinator.async_close)

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(
        entry, platforms(coordinator.allow_write)
    )
    return True


def _remove_writing_entities(hass: HomeAssistant, entry: JunkersEmsConfigEntry) -> None:
    """Remove the controls that are left from a time with write access."""
    registry = er.async_get(hass)
    write_only = {f"{entry.entry_id}_boiler_{key}" for key in WRITE_ONLY_KEYS}
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain in WRITE_PLATFORMS or entity.unique_id in write_only:
            registry.async_remove(entity.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: JunkersEmsConfigEntry) -> bool:
    """Unload a config entry and keep the history of the derived figures."""
    coordinator = entry.runtime_data
    unloaded = await hass.config_entries.async_unload_platforms(
        entry, platforms(coordinator.allow_write)
    )
    if unloaded:
        await coordinator.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: JunkersEmsConfigEntry) -> None:
    """Delete the stored history when the entry is removed."""
    store: Store[dict[str, Any]] = Store(
        hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
    )
    await store.async_remove()
