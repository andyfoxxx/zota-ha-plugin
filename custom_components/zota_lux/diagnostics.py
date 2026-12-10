"""Diagnostics support for ZOTA Lux."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from . import ZotaLuxHassData
from .const import CONF_BOILER_ID, CONF_PASSWORD, DOMAIN

TO_REDACT = {CONF_PASSWORD, CONF_BOILER_ID}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    state = data.state
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "state": asdict(state) if state else None,
        "last_update_success": data.coordinator.last_update_success,
    }
