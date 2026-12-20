"""Select platform: operating mode of the controller (only with write access)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DEVICE_THERMOSTAT, HEATING_CIRCUIT, MODE_OPTIONS
from .coordinator import JunkersEmsConfigEntry, JunkersEmsCoordinator
from .entity import JunkersEmsEntity, async_add_when_reported

# Writes are serialized by the coordinator.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JunkersEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the operating mode once the controller reports it."""
    async_add_when_reported(
        entry,
        async_add_entities,
        lambda data: data.thermostat_mode is not None,
        OperatingModeSelect,
    )


class OperatingModeSelect(JunkersEmsEntity, SelectEntity):
    """Operating mode of the heating circuit."""

    _attr_translation_key = "operating_mode"
    _attr_options = MODE_OPTIONS

    def __init__(self, coordinator: JunkersEmsCoordinator) -> None:
        """Initialize the select."""
        super().__init__(coordinator, DEVICE_THERMOSTAT, f"{HEATING_CIRCUIT}_mode")

    @property
    def available(self) -> bool:
        """Return True while the controller reports a known mode."""
        return super().available and self.coordinator.data.thermostat_mode is not None

    @property
    def current_option(self) -> str | None:
        """Return the mode read from the controller."""
        return self.coordinator.data.thermostat_mode

    async def async_select_option(self, option: str) -> None:
        """Write a new mode."""
        await self.coordinator.async_set_thermostat_mode(option)
