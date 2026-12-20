"""Sensors of the Junkers EMS integration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPressure,
    UnitOfRatio,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_CALORIFIC_VALUE,
    CONF_GAS_METER,
    CONF_GAS_METER_UNIT,
    CONF_HEAT_PUMP_HEAT,
    DEVICE_BOILER,
    DEVICE_GATEWAY,
    DEVICE_THERMOSTAT,
    DOMAIN,
    GAS_UNIT_KWH,
    GAS_UNIT_M3,
    MODE_OPTIONS,
)
from .coordinator import (
    GAS_ENERGY_TODAY,
    GAS_RELEASE_CHANGEABLE_FROM,
    GAS_SHARE_TODAY,
    GAS_VOLUME_TODAY,
    HEAT_PUMP_HEAT_TODAY,
    RUNTIME_PER_START_24H,
    RUNTIME_PER_START_TOTAL,
    STARTS_LAST_HOUR,
    STARTS_TODAY,
    JunkersEmsConfigEntry,
    JunkersEmsCoordinator,
    JunkersEmsData,
)
from .entity import JunkersEmsEntity
from .parsing import get_path, parse_enum, parse_number, parse_text

PARALLEL_UPDATES = 0

MODE_TYPE_OPTIONS = ["nofrost", "eco", "heat"]


class ValueKind(StrEnum):
    """How a reported value is interpreted."""

    NUMBER = "number"
    TEXT = "text"
    ENUM = "enum"


@dataclass(frozen=True, kw_only=True)
class EmsSensorDescription(SensorEntityDescription):
    """A value reported by the gateway.

    ``path`` is the dotted path inside the data of ``device`` (for the gateway
    inside ``/api/system``).
    """

    device: str
    path: str
    kind: ValueKind = ValueKind.NUMBER

    def raw_value(self, data: JunkersEmsData) -> Any:
        """Return the value as reported, None if the gateway does not report it."""
        source = (
            data.system
            if self.device == DEVICE_GATEWAY
            else data.devices.get(self.device)
        )
        return get_path(source, self.path)


@dataclass(frozen=True, kw_only=True)
class DerivedSensorDescription(SensorEntityDescription):
    """A value computed by the integration (always on the boiler device)."""


def _temperature(
    device: str, path: str, translation_key: str, *, enabled: bool = True
) -> EmsSensorDescription:
    return EmsSensorDescription(
        key=path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=enabled,
    )


def _percent(
    device: str,
    path: str,
    translation_key: str,
    *,
    enabled: bool = True,
    diagnostic: bool = False,
) -> EmsSensorDescription:
    return EmsSensorDescription(
        key=path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_registry_enabled_default=enabled,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
    )


def _counter(
    device: str, path: str, translation_key: str, *, enabled: bool = True
) -> EmsSensorDescription:
    return EmsSensorDescription(
        key=path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=enabled,
    )


def _minutes_total(
    device: str, path: str, translation_key: str, *, enabled: bool = True
) -> EmsSensorDescription:
    return EmsSensorDescription(
        key=path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=0,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=enabled,
    )


def _energy_total(device: str, path: str, translation_key: str) -> EmsSensorDescription:
    return EmsSensorDescription(
        key=path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    )


def _text(
    device: str,
    path: str,
    translation_key: str,
    *,
    enabled: bool = True,
    key: str | None = None,
) -> EmsSensorDescription:
    return EmsSensorDescription(
        key=key or path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        kind=ValueKind.TEXT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=enabled,
    )


def _enum(
    device: str, path: str, translation_key: str, options: list[str]
) -> EmsSensorDescription:
    return EmsSensorDescription(
        key=path.replace(".", "_"),
        device=device,
        path=path,
        translation_key=translation_key,
        kind=ValueKind.ENUM,
        device_class=SensorDeviceClass.ENUM,
        options=options,
    )


SENSORS: tuple[EmsSensorDescription, ...] = (
    # --- Boiler ---------------------------------------------------------------
    _temperature(DEVICE_BOILER, "curflowtemp", "flow_temperature"),
    _temperature(DEVICE_BOILER, "rettemp", "return_temperature"),
    _temperature(DEVICE_BOILER, "selflowtemp", "flow_setpoint"),
    _temperature(DEVICE_BOILER, "heatingtemp", "flow_limit"),
    _percent(DEVICE_BOILER, "curburnpow", "burner_power"),
    _counter(DEVICE_BOILER, "burnstarts", "burner_starts"),
    _minutes_total(DEVICE_BOILER, "burnworkmin", "burner_runtime"),
    _minutes_total(DEVICE_BOILER, "ubauptime", "operating_time"),
    EmsSensorDescription(
        key="syspress",
        device=DEVICE_BOILER,
        path="syspress",
        translation_key="system_pressure",
        device_class=SensorDeviceClass.PRESSURE,
        native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    _temperature(DEVICE_BOILER, "dhw.curtemp", "dhw_temperature"),
    _temperature(DEVICE_BOILER, "dhw.seltemp", "dhw_setpoint"),
    _text(DEVICE_BOILER, "lastcode", "last_error_code"),
    _text(DEVICE_BOILER, "servicecode", "service_code"),
    EmsSensorDescription(
        key="servicecodenumber",
        device=DEVICE_BOILER,
        path="servicecodenumber",
        translation_key="service_code_number",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Boiler, disabled by default
    _counter(DEVICE_BOILER, "heatstarts", "heating_starts", enabled=False),
    _minutes_total(DEVICE_BOILER, "heatworkmin", "heating_runtime", enabled=False),
    _percent(DEVICE_BOILER, "heatingpumpmod", "pump_modulation", enabled=False),
    _percent(DEVICE_BOILER, "selburnpow", "burner_power_limit", enabled=False),
    _temperature(DEVICE_BOILER, "boiltemp", "boiler_temperature", enabled=False),
    _temperature(DEVICE_BOILER, "outdoortemp", "outdoor_temperature", enabled=False),
    _temperature(DEVICE_BOILER, "exhausttemp", "exhaust_temperature", enabled=False),
    EmsSensorDescription(
        key="flamecurr",
        device=DEVICE_BOILER,
        path="flamecurr",
        translation_key="flame_current",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.MICROAMPERE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    _temperature(
        DEVICE_BOILER, "dhw.storagetemp1", "dhw_storage_temperature", enabled=False
    ),
    _temperature(DEVICE_BOILER, "dhw.settemp", "dhw_set_temperature", enabled=False),
    _counter(DEVICE_BOILER, "dhw.starts", "dhw_starts", enabled=False),
    _minutes_total(DEVICE_BOILER, "dhw.workm", "dhw_runtime", enabled=False),
    _energy_total(DEVICE_BOILER, "nrgtotal", "energy_total"),
    _energy_total(DEVICE_BOILER, "nrgheat", "energy_heating"),
    _energy_total(DEVICE_BOILER, "dhw.nrg", "energy_dhw"),
    _text(DEVICE_BOILER, "maintenancemessage", "maintenance_message", enabled=False),
    # --- Thermostat (heating circuit 1) ----------------------------------------
    _enum(DEVICE_THERMOSTAT, "hc1.mode", "operating_mode", MODE_OPTIONS),
    _enum(DEVICE_THERMOSTAT, "hc1.modetype", "mode_type", MODE_TYPE_OPTIONS),
    _temperature(DEVICE_THERMOSTAT, "hc1.seltemp", "room_setpoint"),
    _temperature(DEVICE_THERMOSTAT, "hc1.currtemp", "room_temperature"),
    _temperature(DEVICE_THERMOSTAT, "hc1.targetflowtemp", "target_flow_temperature"),
    _temperature(DEVICE_THERMOSTAT, "hc1.minflowtemp", "min_flow_temperature"),
    _temperature(DEVICE_THERMOSTAT, "hc1.maxflowtemp", "max_flow_temperature"),
    _temperature(DEVICE_THERMOSTAT, "hc1.designtemp", "design_temperature"),
    _temperature(DEVICE_THERMOSTAT, "hc1.summertemp", "summer_temperature"),
    _text(DEVICE_THERMOSTAT, "errorcode", "error_code"),
    # Thermostat, disabled by default
    _text(DEVICE_THERMOSTAT, "lastcode", "last_error_code", enabled=False),
    _temperature(DEVICE_THERMOSTAT, "hc1.heattemp", "heat_temperature", enabled=False),
    _temperature(DEVICE_THERMOSTAT, "hc1.ecotemp", "eco_temperature", enabled=False),
    _temperature(
        DEVICE_THERMOSTAT, "hc1.nofrosttemp", "nofrost_temperature", enabled=False
    ),
    _text(DEVICE_THERMOSTAT, "hc1.program", "program", enabled=False),
    _text(DEVICE_THERMOSTAT, "hc1.heatingtype", "heating_type", enabled=False),
    _text(DEVICE_THERMOSTAT, "hc1.controlmode", "control_mode", enabled=False),
    # --- Gateway ----------------------------------------------------------------
    _text(DEVICE_GATEWAY, "system.version", "firmware_version"),
    _text(DEVICE_GATEWAY, "bus.busProtocol", "bus_protocol", enabled=False),
    _percent(
        DEVICE_GATEWAY,
        "bus.busRxLineQuality",
        "rx_quality",
        enabled=False,
        diagnostic=True,
    ),
    _percent(
        DEVICE_GATEWAY,
        "bus.busTxLineQuality",
        "tx_quality",
        enabled=False,
        diagnostic=True,
    ),
)

BURNER_SENSORS: tuple[DerivedSensorDescription, ...] = (
    DerivedSensorDescription(
        key=STARTS_LAST_HOUR,
        translation_key=STARTS_LAST_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    DerivedSensorDescription(
        key=STARTS_TODAY,
        translation_key=STARTS_TODAY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    DerivedSensorDescription(
        key=RUNTIME_PER_START_24H,
        translation_key=RUNTIME_PER_START_24H,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    DerivedSensorDescription(
        key=RUNTIME_PER_START_TOTAL,
        translation_key=RUNTIME_PER_START_TOTAL,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
)

GAS_VOLUME_SENSOR = DerivedSensorDescription(
    key=GAS_VOLUME_TODAY,
    translation_key=GAS_VOLUME_TODAY,
    device_class=SensorDeviceClass.GAS,
    native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
    state_class=SensorStateClass.TOTAL_INCREASING,
    suggested_display_precision=2,
)
GAS_ENERGY_SENSOR = DerivedSensorDescription(
    key=GAS_ENERGY_TODAY,
    translation_key=GAS_ENERGY_TODAY,
    device_class=SensorDeviceClass.ENERGY,
    native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    state_class=SensorStateClass.TOTAL_INCREASING,
    suggested_display_precision=1,
)
HEAT_PUMP_HEAT_SENSOR = DerivedSensorDescription(
    key=HEAT_PUMP_HEAT_TODAY,
    translation_key=HEAT_PUMP_HEAT_TODAY,
    device_class=SensorDeviceClass.ENERGY,
    native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    state_class=SensorStateClass.TOTAL_INCREASING,
    suggested_display_precision=1,
    entity_registry_enabled_default=False,
)
GAS_SHARE_SENSOR = DerivedSensorDescription(
    key=GAS_SHARE_TODAY,
    translation_key=GAS_SHARE_TODAY,
    native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=0,
)

# Only with write access: from when the gas release can be switched again.
CONTROL_SENSORS: tuple[DerivedSensorDescription, ...] = (
    DerivedSensorDescription(
        key=GAS_RELEASE_CHANGEABLE_FROM,
        translation_key=GAS_RELEASE_CHANGEABLE_FROM,
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
)

METER_SENSORS = (
    GAS_VOLUME_SENSOR,
    GAS_ENERGY_SENSOR,
    HEAT_PUMP_HEAT_SENSOR,
    GAS_SHARE_SENSOR,
)


def meter_sensors(options: dict[str, Any]) -> list[DerivedSensorDescription]:
    """Return the meter-based sensors that the configured options allow."""
    descriptions: list[DerivedSensorDescription] = []
    has_gas_energy = False
    if options.get(CONF_GAS_METER):
        unit = options.get(CONF_GAS_METER_UNIT, GAS_UNIT_M3)
        if unit == GAS_UNIT_M3:
            descriptions.append(GAS_VOLUME_SENSOR)
        has_gas_energy = unit == GAS_UNIT_KWH or bool(options.get(CONF_CALORIFIC_VALUE))
        if has_gas_energy:
            descriptions.append(GAS_ENERGY_SENSOR)
    if options.get(CONF_HEAT_PUMP_HEAT):
        descriptions.append(HEAT_PUMP_HEAT_SENSOR)
        if has_gas_energy:
            descriptions.append(GAS_SHARE_SENSOR)
    return descriptions


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JunkersEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors and add values that show up later."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    active = meter_sensors(dict(entry.options))
    async_add_entities(
        DerivedSensor(coordinator, description) for description in active
    )

    # Meter sensors whose source was removed in the options must not linger.
    registry = er.async_get(hass)
    for description in METER_SENSORS:
        if description in active:
            continue
        unique_id = f"{entry.entry_id}_{DEVICE_BOILER}_{description.key}"
        if entity_id := registry.async_get_entity_id("sensor", DOMAIN, unique_id):
            registry.async_remove(entity_id)

    @callback
    def _add_new() -> None:
        data = coordinator.data
        entities: list[SensorEntity] = []
        for description in SENSORS:
            uid = f"{description.device}_{description.key}"
            if uid in added or description.raw_value(data) is None:
                continue
            added.add(uid)
            entities.append(EmsSensor(coordinator, description))
        if (
            "burner" not in added
            and get_path(data.devices.get(DEVICE_BOILER), "burnstarts") is not None
        ):
            added.add("burner")
            entities.extend(
                DerivedSensor(coordinator, description)
                for description in BURNER_SENSORS
            )
        if (
            coordinator.allow_write
            and "control" not in added
            and data.gas_locked is not None
        ):
            added.add("control")
            entities.extend(
                DerivedSensor(coordinator, description)
                for description in CONTROL_SENSORS
            )
        if entities:
            async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class EmsSensor(JunkersEmsEntity, SensorEntity):
    """A value reported by the gateway."""

    entity_description: EmsSensorDescription

    def __init__(
        self, coordinator: JunkersEmsCoordinator, description: EmsSensorDescription
    ) -> None:
        """Initialize the sensor."""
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
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit; temperatures follow the setting of the gateway."""
        description = self.entity_description
        if (
            description.device_class is SensorDeviceClass.TEMPERATURE
            and self.coordinator.data.fahrenheit
        ):
            return UnitOfTemperature.FAHRENHEIT
        return description.native_unit_of_measurement

    @property
    def native_value(self) -> str | float | int | None:
        """Return the value in the format Home Assistant expects."""
        description = self.entity_description
        raw = description.raw_value(self.coordinator.data)
        if description.kind is ValueKind.TEXT:
            return parse_text(raw)
        if description.kind is ValueKind.ENUM:
            return parse_enum(raw, description.options or [])
        return parse_number(raw)


class DerivedSensor(JunkersEmsEntity, SensorEntity):
    """A value computed by the integration."""

    entity_description: DerivedSensorDescription

    def __init__(
        self, coordinator: JunkersEmsCoordinator, description: DerivedSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, DEVICE_BOILER, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | int | datetime | None:
        """Return the computed value, unknown while it cannot be computed."""
        return self.coordinator.data.derived.get(self.entity_description.key)
