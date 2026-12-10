"""Switch entities for ZOTA Lux."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api import ZotaProtocolError
from .const import DOMAIN
from .entity import ZotaLuxEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux switches."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ZotaLuxPowerSwitch(data)])


class ZotaLuxPowerSwitch(ZotaLuxEntity, SwitchEntity):
    """Включение котла (мощность 0 ↔ запомненные ступени)."""

    _attr_name = "Котёл"
    _attr_translation_key = "boiler_power"
    _attr_icon = "mdi:power"

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data)
        self._attr_unique_id = f"{data.unique_id}_power"
        self._restore_power = 3

    @property
    def is_on(self) -> bool:
        return self.data.state.states.power_set > 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            await self.data.client.set_power(self._restore_power or 3)
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось включить котёл: {err}") from err
        await self.data.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        power = self.data.state.states.power_set
        if power > 0:
            self._restore_power = power
        try:
            await self.data.client.set_power(0)
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось выключить котёл: {err}") from err
        await self.data.coordinator.async_request_refresh()
