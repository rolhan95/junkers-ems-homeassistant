"""Switch platform: the gas release (only with write access)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DEVICE_BOILER
from .coordinator import JunkersEmsConfigEntry, JunkersEmsCoordinator
from .entity import JunkersEmsEntity, async_add_when_reported

# Writes are serialized by the coordinator.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JunkersEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the gas release once the gateway reports the lock."""
    async_add_when_reported(
        entry,
        async_add_entities,
        lambda data: data.gas_locked is not None,
        GasReleaseSwitch,
    )


class GasReleaseSwitch(JunkersEmsEntity, SwitchEntity):
    """On: the boiler may heat. Off: the gateway keeps the heating off.

    The state is always the one read from the gateway. Nothing is restored or
    written when Home Assistant starts.
    """

    _attr_translation_key = "gas_release"

    def __init__(self, coordinator: JunkersEmsCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, DEVICE_BOILER, "gas_release")

    @property
    def available(self) -> bool:
        """Return True while the gateway reports the lock."""
        return super().available and self.coordinator.data.gas_locked is not None

    @property
    def is_on(self) -> bool | None:
        """Return True if the boiler is released."""
        locked = self.coordinator.data.gas_locked
        return None if locked is None else not locked

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Release the boiler."""
        await self.coordinator.async_set_gas_lock(False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Lock the boiler."""
        await self.coordinator.async_set_gas_lock(True)

    async def async_legionella_boost(self, duration: timedelta) -> None:
        """Release the boiler once for the given time."""
        await self.coordinator.async_legionella_boost(duration)
