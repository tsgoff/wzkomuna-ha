"""Constants for the komuna Wasserzählerkarte Online (WZKO) integration."""

from __future__ import annotations

DOMAIN = "wzkomuna"

DEFAULT_PORTAL_BASE_URL = "https://wzko.komuna.net/Citizen"
DEFAULT_SCAN_INTERVAL_HOURS = 12
MIN_SCAN_INTERVAL_HOURS = 1
MAX_SCAN_INTERVAL_HOURS = 168

# Config & options keys
CONF_PORTAL_URL = "portal_url"
CONF_SOURCE_SENSOR = "source_sensor"
CONF_ROUNDING_MODE = "rounding_mode"
CONF_SCAN_INTERVAL_HOURS = "scan_interval_hours"

# Rounding modes for converting float sensor values to integer m³
ROUNDING_FLOOR = "floor"
ROUNDING_ROUND = "round"
ROUNDING_CEIL = "ceil"
ROUNDING_MODES = (ROUNDING_FLOOR, ROUNDING_ROUND, ROUNDING_CEIL)

# Services
SERVICE_SUBMIT_READING = "submit_reading"
SERVICE_REFRESH = "refresh"

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_READING = "reading"
ATTR_ENTITY_ID = "entity_id"
ATTR_READING_DATE = "reading_date"
ATTR_ROUNDING_MODE = "rounding_mode"
ATTR_DRY_RUN = "dry_run"

# Storage
STORAGE_VERSION = 1
STORAGE_KEY_PREFIX = f"{DOMAIN}_state"

# Liters unit aliases (converted to m³ by dividing by 1000)
LITER_UNITS = {"l", "liter", "liters", "litre", "litres"}
CUBIC_METER_UNITS = {"m³", "m3", "cbm", "cubic meters", "cubic metres", ""}
