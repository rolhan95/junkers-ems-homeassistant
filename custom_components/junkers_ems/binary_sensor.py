"""Binary sensors of the Junkers EMS integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DEVICE_BOILER, DEVICE_GATEWAY, DEVICE_THERMOSTAT
from .coordinator import (
    GAS_LOCK_INEFFECTIVE,
    JunkersEmsConfigEntry,
    JunkersEmsCoordinator,
    JunkersEmsData,
)
from .entity import JunkersEmsEntity
from .parsing import get_path, parse_bool

PARALLEL_UPDATES = 0


def _bus_connected(value: Any) -> bool | None:
    """Translate the bus status text of EMS-ESP."""
    if not isinstance(value, str):
        return None
    return value.strip().lower().startswith("connected")


@dataclass(frozen=True, kw_only=True)
class EmsBinarySensorDescription(BinarySensorEntityDescription):
    """A boolean reported by the gateway."""

    device: str
    path: str
    value_fn: Callable[[Any], bool | None] = parse_bool

    def raw_value(self, data: JunkersEmsData) -> Any:
        """Return the value as reported, None if the gateway does not report it."""
        source = (
            data.system
            if self.device == DEVICE_GATEWAY
            else data.devices.get(self.device)
        )
        return get_path(source, self.path)


def _binary(
    device: str,
    path: str,
    translation_key: str,
    *,
    device_class: BinarySensorDeviceClass | None = None,
    enabled: bool = True,
    diagnostic: bool = False,
    value_fn: Callable[[Any], bool | None] = parse_bool,
) -> EmsBinarySensorDescription:
    return EmsBinarySensorDescription(
        key=path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        device_class=device_class,
        entity_registry_enabled_default=enabled,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        value_fn=value_fn,
    )


RUNNING = BinarySensorDeviceClass.RUNNING

BINARY_SENSORS: tuple[EmsBinarySensorDescription, ...] = (
    # --- Boiler ---------------------------------------------------------------
    _binary(DEVICE_BOILER, "heatingactive", "heating_active", device_class=RUNNING),
    _binary(DEVICE_BOILER, "tapwateractive", "dhw_active", device_class=RUNNING),
    _binary(DEVICE_BOILER, "burngas", "burner", device_class=RUNNING),
    _binary(DEVICE_BOILER, "heatingpump", "heating_pump", device_class=RUNNING),
    _binary(DEVICE_BOILER, "heatingoff", "gas_lock"),
    _binary(DEVICE_BOILER, "heatingactivated", "heating_enabled"),
    # Boiler, disabled by default
    _binary(DEVICE_BOILER, "fanwork", "fan", device_class=RUNNING, enabled=False),
    _binary(DEVICE_BOILER, "ignwork", "ignition", device_class=RUNNING, enabled=False),
    _binary(DEVICE_BOILER, "dhw.3wayvalve", "dhw_valve", enabled=False),
    _binary(DEVICE_BOILER, "dhw.activated", "dhw_enabled", enabled=False),
    _binary(DEVICE_BOILER, "dhw.disinfecting", "dhw_disinfecting", enabled=False),
    _binary(
        DEVICE_BOILER,
        "dhw.charging",
        "dhw_charging",
        device_class=RUNNING,
        enabled=False,
    ),
    # --- Thermostat -------------------------------------------------------------
    _binary(DEVICE_THERMOSTAT, "dhw.charge", "dhw_charge", enabled=False),
    # --- Gateway ----------------------------------------------------------------
    _binary(DEVICE_GATEWAY, "settings.readonlyMode", "readonly_mode", diagnostic=True),
    _binary(DEVICE_GATEWAY, "system.txpause", "tx_paused", diagnostic=True),
    _binary(
        DEVICE_GATEWAY,
        "bus.busStatus",
        "bus_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        diagnostic=True,
        value_fn=_bus_connected,
    ),
)


# Only with write access: the boiler keeps heating although it is locked.
CONTROL_BINARY_SENSORS: tuple[BinarySensorEntityDescription, ...] = (
    BinarySensorEntityDescription(
        key=GAS_LOCK_INEFFECTIVE,
        translation_key=GAS_LOCK_INEFFECTIVE,
        device_class=BinarySensorDeviceClass.PROBLEM,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JunkersEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors and add values that show up later."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _add_new() -> None:
        entities: list[BinarySensorEntity] = []
        if (
            coordinator.allow_write
            and "control" not in added
            and coordinator.data.gas_locked is not None
        ):
            added.add("control")
            entities.extend(
                DerivedBinarySensor(coordinator, description)
                for description in CONTROL_BINARY_SENSORS
            )
        for description in BINARY_SENSORS:
            uid = f"{description.device}_{description.key}"
            if uid in added or description.raw_value(coordinator.data) is None:
                continue
            added.add(uid)
            entities.append(EmsBinarySensor(coordinator, description))
        if entities:
            async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class EmsBinarySensor(JunkersEmsEntity, BinarySensorEntity):
    """A boolean reported by the gateway."""

    entity_description: EmsBinarySensorDescription

    def __init__(
        self,
        coordinator: JunkersEmsCoordinator,
        description: EmsBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, description.device, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Return True while the gateway reports this value."""
        return (
            super().available
            and self.entity_description.raw_value(self.coordinator.data) is not None
        )

    @property
    def is_on(self) -> bool | None:
        """Return the state, unknown if the value cannot be interpreted."""
        description = self.entity_description
        return description.value_fn(description.raw_value(self.coordinator.data))


class DerivedBinarySensor(JunkersEmsEntity, BinarySensorEntity):
    """A state computed by the integration (always on the boiler device)."""

    def __init__(
        self,
        coordinator: JunkersEmsCoordinator,
        description: BinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, DEVICE_BOILER, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the computed state, unknown while it cannot be computed."""
        value = self.coordinator.data.derived.get(self.entity_description.key)
        return value if isinstance(value, bool) else None
