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
from .const import DOMAIN
from .entity import ZotaLuxEntity


def _read_sensor_temp(data: ZotaLuxHassData, entity_id: str | None) -> float | None:
    """Текущее значение датчика температуры HA (или None)."""
    if not entity_id:
        return None
    state = data.hass.states.get(entity_id)
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ZOTA Lux climate entity."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ZotaLuxClimate(data)])


class ZotaLuxClimate(ZotaLuxEntity, ClimateEntity):
    """Контур отопления.

    Целевая температура следует активному способу регулирования:
      coolant    -> заданная t теплоносителя (30..90 °C)
      room       -> заданная t помещения (5..35 °C)
      pid        -> заданная температура ПИД (5..35 °C)
      weather    -> уставка по погоде (только чтение)
      thermostat -> t расписания термостата (только чтение)
    """

    _attr_name = "Отопление"
    _attr_translation_key = "heating"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data)
        self._attr_unique_id = f"{data.unique_id}_climate"
        self._restore_power = 3

    @property
    def target_temperature_step(self) -> float:
        """В режиме ПИД цель задаётся с точностью 0.1 °C."""
        return 0.1 if self._mode == "pid" else 1.0

    @property
    def _mode(self) -> str:
        return self.data.regulator.mode.value

    @property
    def min_temp(self) -> float:
        return 30.0 if self._mode == "coolant" else 5.0

    @property
    def max_temp(self) -> float:
        return 90.0 if self._mode == "coolant" else 35.0

    @property
    def native_current_temperature(self) -> float | None:
        # в режиме ПИД показываем температуру именно того датчика,
        # по которому идёт регулирование (как в smart_thermostat)
        if self._mode == "pid":
            temp = _read_sensor_temp(self.data, self.data.regulator.pid_sensor)
            if temp is not None:
                return temp
        state = self.data.state
        if self._mode == "room":
            return state.temperatures.room
        return state.temperatures.coolant

    @property
    def native_target_temperature(self) -> float | None:
        state = self.data.state
        mode = self._mode
        if mode == "coolant":
            return state.setpoints.coolant
        if mode == "room":
            return state.setpoints.room
        if mode == "pid":
            return self.data.regulator.pid.params.setpoint
        if mode == "weather":
            return state.setpoints.weather
        return state.setpoints.thermostat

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
        mode = self._mode
        value = int(round(temp))
        try:
            if mode == "coolant":
                await self.data.client.set_coolant_setpoint(value)
            elif mode == "room":
                await self.data.client.set_room_setpoint(value)
            elif mode == "pid":
                self.data.regulator.pid.params.setpoint = float(temp)
                self.data.regulator.pid.reset()
                self.data.save_pid_options()
            else:
                raise HomeAssistantError(
                    "В этом режиме уставка задаётся расписанием/погодой — "
                    "смените «Способ регулирования температуры» для ручной установки"
                )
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
