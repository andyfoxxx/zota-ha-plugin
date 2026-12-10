"""Select entities for ZOTA Lux (thermostat mode)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api import ZotaProtocolError
from .api.protocol import TmState
from .const import DOMAIN
from .entity import ZotaLuxEntity

# Define$ThermostatMode
MODES = {
    "nu": 0,  # термостат отключён
    "workday": 1,  # рабочий день
    "holiday": 2,  # выходной
    "week": 3,  # неделя
    "total": 4,  # общий
}
MODE_NAMES = {v: k for k, v in MODES.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux select entities."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ZotaLuxThermostatMode(data)])


class ZotaLuxThermostatMode(ZotaLuxEntity, SelectEntity):
    """Режим термостата котла."""

    _attr_name = "Режим термостата"
    _attr_translation_key = "thermostat_mode"
    _attr_options = list(MODES)

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data)
        self._attr_unique_id = f"{data.unique_id}_thermostat_mode"

    @property
    def current_option(self) -> str | None:
        return MODE_NAMES.get(self.data.state.states.thermostat_mode)

    async def async_select_option(self, option: str) -> None:
        mode = MODES.get(option)
        if mode is None:
            raise HomeAssistantError(f"Неизвестный режим: {option}")
        try:
            tm = await self.data.client.get_tmstate()
            tm.mode = mode
            await self.data.client.set_thermostat(tm)
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось записать режим: {err}") from err
        await self.data.coordinator.async_request_refresh()
