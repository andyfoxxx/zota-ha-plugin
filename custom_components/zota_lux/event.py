"""Event entity: boiler alarm/warning transitions."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api.protocol import ERROR_BITS, WARNING_BITS
from .const import DOMAIN
from .entity import ZotaLuxEntity

EVENT_LABELS = {
    **{name: f"Ошибка: {name}" for name in ERROR_BITS.values()},
    **{name: f"Предупреждение: {name}" for name in WARNING_BITS.values()},
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ZOTA Lux event entity."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ZotaLuxAlarmEvent(data)])


class ZotaLuxAlarmEvent(ZotaLuxEntity, EventEntity):
    """Fires when a new alarm/warning bit appears in the boiler state."""

    _attr_name = "События котла"
    _attr_translation_key = "boiler_events"
    _attr_event_types = list(EVENT_LABELS)

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data)
        self._attr_unique_id = f"{data.unique_id}_events"
        self._seen_errors = 0
        self._seen_warnings = 0

    def _handle_coordinator_update(self) -> None:
        alarms = self.data.state.alarms
        new_errors = alarms.error_flags & ~self._seen_errors
        new_warnings = alarms.warning_flags & ~self._seen_warnings
        self._seen_errors = alarms.error_flags
        self._seen_warnings = alarms.warning_flags

        for mask, name in ERROR_BITS.items():
            if new_errors & mask:
                self._trigger_event(name, {"message": EVENT_LABELS[name]})
        for mask, name in WARNING_BITS.items():
            if new_warnings & mask:
                self._trigger_event(name, {"message": EVENT_LABELS[name]})
        super()._handle_coordinator_update()
