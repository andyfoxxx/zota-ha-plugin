"""Constants for the ZOTA Lux (ZOTA LAN) integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "zota_lux"

# --- Transport -------------------------------------------------------------
DEFAULT_TCP_PORT: Final = 1977  # ZOTA LAN module local protocol port
DEFAULT_HOST: Final = "192.168.88.28"
CONNECT_TIMEOUT: Final = 5.0
IO_TIMEOUT: Final = 5.0
DEFAULT_SCAN_INTERVAL: Final = timedelta(seconds=30)

# --- Config entry keys -----------------------------------------------------
CONF_HOST: Final = "host"
CONF_PORT: Final = "port"
CONF_BOILER_ID: Final = "boiler_id"
CONF_PASSWORD: Final = "password"
CONF_TRANSPORT: Final = "transport"
CONF_SCAN_INTERVAL: Final = "scan_interval"

TRANSPORT_LAN: Final = "lan"
TRANSPORT_CLOUD: Final = "cloud"

# --- Cloud (fallback) ------------------------------------------------------
CLOUD_BASE_URL: Final = "http://control.zota.ru:81"

# --- Platforms -------------------------------------------------------------
PLATFORMS: Final = [
    "binary_sensor",
    "button",
    "climate",
    "event",
    "number",
    "select",
    "sensor",
    "switch",
]

# --- Device / entities -----------------------------------------------------
MANUFACTURER: Final = "ZOTA"
DEFAULT_MODEL: Final = "ZOTA Lux"
