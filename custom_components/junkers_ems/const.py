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

# Limits for everything the gateway sends: an answer is never read beyond
# this size, and no text of the gateway gets longer than this.
MAX_RESPONSE_BYTES: Final = 512 * 1024
MAX_TEXT_LENGTH: Final = 255
MAX_ERROR_TEXT_LENGTH: Final = 200
# Number of EMS devices read for the diagnostics download at most
MAX_DIAGNOSTIC_DEVICES: Final = 20

STORAGE_VERSION: Final = 1

# --- Writing (only with "allow write access") -------------------------------

# Config entry options, both in minutes
CONF_MIN_RUNTIME: Final = "min_runtime"
CONF_MIN_LOCK_TIME: Final = "min_lock_time"
DEFAULT_MIN_RUNTIME: Final = 120
DEFAULT_MIN_LOCK_TIME: Final = 30
MAX_MIN_TIME: Final = 720

# Flow temperature limit (heatingtemp), fixed range in degrees Celsius
FLOW_LIMIT_MIN: Final = 30
FLOW_LIMIT_MAX: Final = 75
# The limit is written at most this often (seconds) and only for a change of
# at least this many kelvin.
FLOW_LIMIT_WRITE_INTERVAL: Final = 900
FLOW_LIMIT_MIN_CHANGE: Final = 1.0

# After a write the value is read back up to this many times.
READBACK_ATTEMPTS: Final = 4
READBACK_DELAY: Final = 2.0

# A lock that is on for this long (seconds) while the burner still heats is
# reported as not effective.
LOCK_EFFECT_DELAY: Final = 300

SERVICE_LEGIONELLA_BOOST: Final = "legionella_boost"
ATTR_DURATION: Final = "duration"
MAX_BOOST_HOURS: Final = 24
# A legionella release lasts at least this long, so it cannot be used to
# switch the boiler on and off in quick succession.
MIN_BOOST_MINUTES: Final = 15

# Heating circuit the controller entities belong to
HEATING_CIRCUIT: Final = "hc1"
MODE_OPTIONS: Final = ["nofrost", "eco", "heat", "auto"]
