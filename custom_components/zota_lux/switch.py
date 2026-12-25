"""Switch entities for ZOTA Lux."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api import ZotaProtocolError
from .api.model import ZotaState
from .const import DOMAIN
from .entity import ZotaLuxEntity

DEFAULT_WEATHER_COEFF = 25


@dataclass(frozen=True, kw_only=True)
class ZotaSwitchEntityDescription(SwitchEntityDescription):
    """Switch bound to :class:`ZotaState` and a client setter."""

    is_on_fn: Callable[[ZotaState], bool] | None = None
    is_on_data_fn: Callable[[ZotaLuxHassData], bool] | None = None
    set_fn: Callable[[ZotaLuxHassData, bool], Awaitable[None]]
    device_group: str | None = None


def _misc_byte(state: ZotaState) -> int:
    """Собрать байт MiscCfg из текущего состояния."""
    misc = state.misc
    value = 0
    if misc.use_on_delay:
        value |= 0x01
    if misc.fine_regulation:
        value |= 0x02
    if misc.add_del_num_allow:
        value |= 0x04
    if misc.use_level_sensor:
        value |= 0x08
    if misc.use_at_neg_t_water:
        value |= 0x10
    if misc.use_relay_overheat:
        value |= 0x20
    return value


def _misc_setter(mask: int, attr: str) -> Callable[[ZotaLuxHassData, bool], Awaitable[None]]:
    async def _set(data: ZotaLuxHassData, on: bool) -> None:
        value = _misc_byte(data.state)
        value = (value | mask) if on else (value & ~mask)
        setattr(data.state.misc, attr, on)  # оптимистично, чтобы byte собрался верно
        await data.client.set_misc_cfg(value)

    return _set


async def _set_power(data: ZotaLuxHassData, on: bool) -> None:
    if on:
        await data.client.set_power(3 if data.state.states.power_set == 0 else data.state.states.power_set)
    else:
        await data.client.set_power(0)


async def _set_weather(data: ZotaLuxHassData, on: bool) -> None:
    """Погодозависимое вкл/выкл через общий режим регулирования.

    Ключевой момент: переключатель и select «Способ регулирования» управляют
    ОДНИМ состоянием — режимом, поэтому двойного управления нет.
    """
    from .regulator import RegulationMode

    state = data.state
    if on:
        await data.regulator.set_mode(
            RegulationMode.WEATHER,
            weather_coeff=state.weather.coeff,
            weather_air=state.weather.air_ust_raw,
        )
    elif data.regulator.mode == RegulationMode.WEATHER:
        await data.regulator.set_mode(
            RegulationMode.COOLANT,
            weather_coeff=state.weather.coeff,
            weather_air=state.weather.air_ust_raw,
        )
    data.save_pid_options()


async def _set_weather_trim(data: ZotaLuxHassData, on: bool) -> None:
    """Заблаговременная погодная компенсация ПИД (feedforward)."""
    data.regulator.weather_enabled = on
    data.save_pid_options()


async def _set_water_warn(data: ZotaLuxHassData, on: bool) -> None:
    misc = data.state.misc
    await data.client.set_low_water_warn(on, misc.low_water_warn)


async def _set_pump_constant(data: ZotaLuxHassData, on: bool) -> None:
    # 0 = насос работает постоянно, иначе таймаут выключения (мин)
    await data.client.set_pump_timeout(0 if on else 1)


SWITCHES: tuple[ZotaSwitchEntityDescription, ...] = (
    ZotaSwitchEntityDescription(
        key="boiler_power",
        translation_key="boiler_power",
        name="Котёл",
        icon="mdi:power",
        is_on_fn=lambda s: s.states.power_set > 0,
        set_fn=_set_power,
    ),
    ZotaSwitchEntityDescription(
        key="weather_enable",
        translation_key="weather_enable",
        name="Погодозависимое регулирование",
        icon="mdi:weather-partly-cloudy",
        device_group="weather",
        is_on_data_fn=lambda d: d.regulator.mode.value == "weather",
        set_fn=_set_weather,
    ),
    ZotaSwitchEntityDescription(
        key="weather_trim",
        translation_key="weather_trim",
        name="ПИД: погодная компенсация",
        icon="mdi:weather-partly-cloudy",
        device_group="pid",
        entity_category=EntityCategory.CONFIG,
        is_on_data_fn=lambda d: d.regulator.weather_enabled,
        set_fn=_set_weather_trim,
    ),
    ZotaSwitchEntityDescription(
        key="low_water_warn_enable",
        translation_key="low_water_warn_enable",
        name="Предупреждение о низкой температуре",
        icon="mdi:thermometer-alert",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda s: s.misc.low_water_warn_enabled,
        set_fn=_set_water_warn,
    ),
    ZotaSwitchEntityDescription(
        key="pump_constant",
        translation_key="pump_constant",
        name="Насос: постоянная работа",
        icon="mdi:pump",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda s: s.misc.pump_timeout == 0,
        set_fn=_set_pump_constant,
    ),
    ZotaSwitchEntityDescription(
        key="use_on_delay",
        translation_key="use_on_delay",
        name="Задержка включения реле",
        icon="mdi:timer-outline",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda s: s.misc.use_on_delay,
        set_fn=_misc_setter(0x01, "use_on_delay"),
    ),
    ZotaSwitchEntityDescription(
        key="use_level_sensor",
        translation_key="use_level_sensor",
        name="Датчик уровня воды",
        icon="mdi:water-alert",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda s: s.misc.use_level_sensor,
        set_fn=_misc_setter(0x08, "use_level_sensor"),
    ),
    ZotaSwitchEntityDescription(
        key="use_at_neg_t_water",
        translation_key="use_at_neg_t_water",
        name="Работа при t теплоносителя ниже 0",
        icon="mdi:snowflake-melt",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda s: s.misc.use_at_neg_t_water,
        set_fn=_misc_setter(0x10, "use_at_neg_t_water"),
    ),
    ZotaSwitchEntityDescription(
        key="use_relay_overheat",
        translation_key="use_relay_overheat",
        name="Контроль перегрева реле",
        icon="mdi:fire-alert",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda s: s.misc.use_relay_overheat,
        set_fn=_misc_setter(0x20, "use_relay_overheat"),
    ),
    ZotaSwitchEntityDescription(
        key="add_del_num_allow",
        translation_key="add_del_num_allow",
        name="Регистрация GSM-номеров",
        icon="mdi:sim",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        is_on_fn=lambda s: s.misc.add_del_num_allow,
        set_fn=_misc_setter(0x04, "add_del_num_allow"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux switches."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(ZotaLuxSwitch(data, d) for d in SWITCHES)


class ZotaLuxSwitch(ZotaLuxEntity, SwitchEntity):
    """Controllable flag of the boiler."""

    entity_description: ZotaSwitchEntityDescription

    def __init__(
        self, data: ZotaLuxHassData, description: ZotaSwitchEntityDescription
    ) -> None:
        super().__init__(data, description.device_group)
        self.entity_description = description
        self._attr_unique_id = f"{data.unique_id}_{description.key}"

    @property
    def is_on(self) -> bool:
        if self.entity_description.is_on_data_fn:
            return self.entity_description.is_on_data_fn(self.data)
        return self.entity_description.is_on_fn(self.data.state)

    async def _set(self, on: bool) -> None:
        try:
            await self.entity_description.set_fn(self.data, on)
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось записать значение: {err}") from err
        await self.data.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs) -> None:  # noqa: ANN003
        await self._set(True)

    async def async_turn_off(self, **kwargs) -> None:  # noqa: ANN003
        await self._set(False)
