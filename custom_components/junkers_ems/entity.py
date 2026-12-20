"""Base entity for the Junkers EMS integration."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEVICE_GATEWAY, DOMAIN
from .coordinator import JunkersEmsConfigEntry, JunkersEmsCoordinator, JunkersEmsData
from .parsing import get_path, parse_text


def gateway_device_kwargs(coordinator: JunkersEmsCoordinator) -> dict[str, Any]:
    """Return the device registry fields of the gateway."""
    system = coordinator.data.system
    return {
        "identifiers": {(DOMAIN, f"{coordinator.config_entry.entry_id}_gateway")},
        "translation_key": DEVICE_GATEWAY,
        "manufacturer": "EMS-ESP",
        "model": parse_text(get_path(system, "system.model")),
        "sw_version": parse_text(get_path(system, "system.version")),
        "configuration_url": coordinator.client.base_url,
    }


def build_device_info(coordinator: JunkersEmsCoordinator, device: str) -> DeviceInfo:
    """Build the device registry information for one of the three devices."""
    if device == DEVICE_GATEWAY:
        return DeviceInfo(**gateway_device_kwargs(coordinator))

    info: dict[str, Any] = coordinator.data.device_info(device) or {}
    # Boiler and thermostat are reached through the gateway.
    via: dict[str, Any] = (
        {"via_device_id": coordinator.gateway_device_id}
        if coordinator.gateway_device_id
        else {}
    )
    return DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.config_entry.entry_id}_{device}")},
        translation_key=device,
        manufacturer=parse_text(info.get("brand")),
        model=parse_text(info.get("name")),
        sw_version=parse_text(info.get("version")),
        **via,
    )


class JunkersEmsEntity(CoordinatorEntity[JunkersEmsCoordinator]):
    """Common base: naming, unique id and device assignment."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: JunkersEmsCoordinator, device: str, key: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._device = device
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{device}_{key}"
        self._attr_device_info = build_device_info(coordinator, device)


@callback
def async_add_when_reported(
    entry: JunkersEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    reported: Callable[[JunkersEmsData], bool],
    create: Callable[[JunkersEmsCoordinator], Entity],
) -> None:
    """Add a control as soon as the gateway reports its value."""
    coordinator = entry.runtime_data
    done = False

    @callback
    def _add() -> None:
        nonlocal done
        if done or not reported(coordinator.data):
            return
        done = True
        async_add_entities([create(coordinator)])

    _add()
    entry.async_on_unload(coordinator.async_add_listener(_add))
