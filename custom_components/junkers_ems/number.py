"""Number platform: the flow temperature limit (only with write access)."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DEVICE_BOILER, FLOW_LIMIT_MAX, FLOW_LIMIT_MIN
from .coordinator import JunkersEmsConfigEntry, JunkersEmsCoordinator
from .entity import JunkersEmsEntity, async_add_when_reported

# Writes are serialized by the coordinator.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JunkersEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the flow temperature limit once the gateway reports it.

    The limits are defined in degrees Celsius, so a gateway that reports
    Fahrenheit gets no control.
    """
    async_add_when_reported(
        entry,
        async_add_entities,
        lambda data: data.flow_limit is not None and not data.fahrenheit,
        FlowLimitNumber,
    )


class FlowLimitNumber(JunkersEmsEntity, NumberEntity):
    """Upper limit of the flow temperature of the boiler (``heatingtemp``)."""

    _attr_translation_key = "flow_temperature_limit"
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = FLOW_LIMIT_MIN
    _attr_native_max_value = FLOW_LIMIT_MAX
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: JunkersEmsCoordinator) -> None:
        """Initialize the number."""
        super().__init__(coordinator, DEVICE_BOILER, "flow_limit")

    @property
    def available(self) -> bool:
        """Return True while the gateway reports the limit in Celsius."""
        data = self.coordinator.data
        return super().available and data.flow_limit is not None and not data.fahrenheit

    @property
    def native_value(self) -> float | None:
        """Return the limit read from the gateway."""
        return self.coordinator.data.flow_limit

    async def async_set_native_value(self, value: float) -> None:
        """Write a new limit (at most every 15 minutes, change of 1 K or more)."""
        await self.coordinator.async_set_flow_limit(value)
