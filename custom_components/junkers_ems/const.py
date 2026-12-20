"""Constants for the Junkers EMS integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "junkers_ems"

# Config entry data
CONF_ALLOW_WRITE: Final = "allow_write"

# Config entry options
CONF_GAS_METER: Final = "gas_meter_entity"
CONF_GAS_METER_UNIT: Final = "gas_meter_unit"
CONF_CALORIFIC_VALUE: Final = "calorific_value"
CONF_HEAT_PUMP_HEAT: Final = "heat_pump_heat_entity"

GAS_UNIT_M3: Final = "m3"
GAS_UNIT_KWH: Final = "kwh"

DEFAULT_SCAN_INTERVAL: Final = 30
MIN_SCAN_INTERVAL: Final = 10
MAX_SCAN_INTERVAL: Final = 300

# Upper limit for the polling interval while the gateway is unreachable.
MAX_BACKOFF_INTERVAL: Final = 300

# Devices of this integration
DEVICE_GATEWAY: Final = "gateway"
DEVICE_BOILER: Final = "boiler"
DEVICE_THERMOSTAT: Final = "thermostat"

# EMS-ESP device types that are polled on every update
POLLED_DEVICE_TYPES: Final = (DEVICE_BOILER, DEVICE_THERMOSTAT)

REQUEST_TIMEOUT: Final = 10
BUSY_RETRIES: Final = 2
BUSY_RETRY_DELAY: Final = 0.5

STORAGE_VERSION: Final = 1
