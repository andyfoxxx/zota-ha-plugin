"""Climate entity (heating circuit) for ZOTA Lux."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api import ZotaProtocolError
from .api.protocol import WATER_MAX, WATER_MIN
from .const import DOMAIN
from .entity import ZotaLuxEntity

# Запоминаем мощность перед выключением, чтобы включить обратно.
ATTR_PREV_POWER = "prev_power"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ZOTA Lux climate entity."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ZotaLuxClimate(data)])


class ZotaLuxClimate(ZotaLuxEntity, ClimateEntity):
    """Контур отопления: заданная t теплоносителя, включение/выключение мощностью."""

    _attr_name = "Отопление"
    _attr_translation_key = "heating"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 1.0
    _attr_min_temp = WATER_MIN
    _attr_max_temp = WATER_MAX
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data)
        self._attr_unique_id = f"{data.unique_id}_climate"
        self._restore_power = 3

    @property
    def native_current_temperature(self) -> float | None:
        return self.data.state.temperatures.coolant

    @property
    def native_target_temperature(self) -> float | None:
        return self.data.state.setpoints.coolant

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.HEAT if self.data.state.states.power_set > 0 else HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction:
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        return HVACAction.HEATING if self.data.state.states.heating else HVACAction.IDLE

    async def async_set_temperature(self, **kwargs: Any) -> None:
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            return
        try:
            await self.data.client.set_coolant_setpoint(int(round(temp)))
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось задать температуру: {err}") from err
        await self.data.coordinator.async_request_refresh()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        try:
            if hvac_mode == HVACMode.OFF:
                power = self.data.state.states.power_set
                if power > 0:
                    self._restore_power = power
                await self.data.client.set_power(0)
            elif hvac_mode == HVACMode.HEAT:
                await self.data.client.set_power(self._restore_power or 3)
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось сменить режим: {err}") from err
        await self.data.coordinator.async_request_refresh()
