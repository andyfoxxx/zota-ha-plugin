"""Number entities (setpoints and parameters) for ZOTA Lux."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api import ZotaProtocolError
from .api.model import ZotaState
from .api.protocol import (
    AIR_MAX,
    AIR_MIN,
    LOW_WATER_WARN_MAX,
    LOW_WATER_WARN_MIN,
    PUMP_TOUT_MAX,
    PUMP_TOUT_MIN,
    WATER_MAX,
    WATER_MIN,
    WEATHER_COEFF_MAX,
    WEATHER_COEFF_MIN,
    WEATHER_OAIR_MAX,
    WEATHER_OAIR_MIN,
)
from .const import DOMAIN
from .entity import ZotaLuxEntity

HOUR_MIN, HOUR_MAX = 0, 23


@dataclass(frozen=True, kw_only=True)
class ZotaNumberEntityDescription(NumberEntityDescription):
    """Number bound to a :class:`ZotaState` field and a client setter."""

    value_fn: Callable[[ZotaState], float | None] | None = None
    value_data_fn: Callable[[ZotaLuxHassData], float | None] | None = None
    set_fn: Callable[[ZotaLuxHassData, float], Awaitable[None]]
    min_fn: Callable[[ZotaState], float] | None = None
    max_fn: Callable[[ZotaState], float] | None = None
    step_fn: Callable[[ZotaState], float] | None = None
    device_group: str | None = None


# --- setters ---------------------------------------------------------------


async def _set_coolant(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_coolant_setpoint(int(value))


async def _set_room(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_room_setpoint(int(value))


def _power_step(state: ZotaState) -> float:
    """Ступень в кВт: номинальная мощность / 3 ступени."""
    return round((state.info.power_kw or 3.0) / 3, 1)


async def _set_power_kw(data: ZotaLuxHassData, value: float) -> None:
    step = _power_step(data.state)
    stages = max(0, min(3, round(value / step)))
    await data.client.set_power(stages)


async def _set_weather_coeff(data: ZotaLuxHassData, value: float) -> None:
    coeff = int(value)
    # Незатронутое поле (t помещения) отправляем ровно тем байтом,
    # который котёл сообщил сам (в т.ч. 0xFF = «нет данных»).
    await data.client.set_weather_cfg(coeff, data.state.weather.air_ust_raw)


async def _set_weather_air(data: ZotaLuxHassData, value: float) -> None:
    # Коэффициент отправляем как есть (0 = погодозависимое выключено):
    # изменение t помещения не должно включать погодозависимое регулирование.
    await data.client.set_weather_cfg(data.state.weather.coeff, int(value))


async def _set_tcorr_room(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_tcorr(int(value), data.state.misc.tcorr_outdoor)


async def _set_tcorr_outdoor(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_tcorr(data.state.misc.tcorr_room, int(value))


async def _set_pump_tout(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_pump_timeout(int(value))


async def _set_low_water_warn(data: ZotaLuxHassData, value: float) -> None:
    state = data.state
    await data.client.set_low_water_warn(
        state.misc.low_water_warn_enabled, int(value)
    )


def _tm_setter(
    modify: Callable[["object", float], None],
) -> Callable[[ZotaLuxHassData, float], Awaitable[None]]:
    """Создаёт setter расписания термостата: читает текущее, меняет поле, пишет."""

    async def _set(data: ZotaLuxHassData, value: float) -> None:
        tm = await data.client.get_tmstate()
        modify(tm, value)
        await data.client.set_thermostat(tm)

    return _set


# --- descriptions ----------------------------------------------------------

def _reg_value(attr: str) -> Callable[[ZotaLuxHassData], float | None]:
    return lambda d: getattr(d.regulator, attr)


def _reg_setter(attr: str, cast=float):  # noqa: ANN001
    async def _set(data: ZotaLuxHassData, value: float) -> None:
        setattr(data.regulator, attr, cast(value))
        data.save_pid_options()

    return _set

async def _set_pid_setpoint(data: ZotaLuxHassData, value: float) -> None:
    """Уставка ПИД хранится в options записи конфигурации."""
    data.regulator.pid.params.setpoint = float(value)
    data.save_pid_options()


def _pid_param_setter(attr: str, cast=float):  # noqa: ANN001
    async def _set(data: ZotaLuxHassData, value: float) -> None:
        setattr(data.regulator.pid.params, attr, cast(value))
        data.regulator.pid.reset()
        data.save_pid_options()

    return _set


def _pid_param_value(attr: str) -> Callable[[ZotaLuxHassData], float | None]:
    return lambda d: getattr(d.regulator.pid.params, attr)


NUMBERS: tuple[ZotaNumberEntityDescription, ...] = (
    ZotaNumberEntityDescription(
        key="coolant_setpoint",
        translation_key="coolant_setpoint",
        name="Заданная температура теплоносителя",
        icon="mdi:thermometer-water",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=WATER_MIN,
        native_max_value=WATER_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.setpoints.coolant,
        set_fn=_set_coolant,
    ),
    ZotaNumberEntityDescription(
        key="room_setpoint",
        translation_key="room_setpoint",
        name="Заданная температура помещения",
        icon="mdi:thermometer",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=AIR_MIN,
        native_max_value=AIR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.setpoints.room,
        set_fn=_set_room,
    ),
    ZotaNumberEntityDescription(
        key="power_kw",
        translation_key="power_kw",
        name="Мощность",
        icon="mdi:flash",
        native_unit_of_measurement="kW",
        native_min_value=0,
        native_max_value=9,
        native_step=3,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: round(s.states.power_set * _power_step(s), 1),
        set_fn=_set_power_kw,
        max_fn=lambda s: s.info.power_kw or 9.0,
        step_fn=_power_step,
    ),
    ZotaNumberEntityDescription(
        key="weather_coeff",
        device_group="weather",
        translation_key="weather_coeff",
        name="Погодозависимое: коэффициент",
        icon="mdi:weather-snowy",
        entity_category=EntityCategory.CONFIG,
        native_min_value=WEATHER_COEFF_MIN,
        native_max_value=WEATHER_COEFF_MAX,
        native_step=1,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.weather.coeff,
        set_fn=_set_weather_coeff,
    ),
    ZotaNumberEntityDescription(
        key="weather_air",
        device_group="weather",
        translation_key="weather_air",
        name="Погодозависимое: заданная t помещения",
        icon="mdi:home-thermometer",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=WEATHER_OAIR_MIN,
        native_max_value=WEATHER_OAIR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.weather.air_ust,
        set_fn=_set_weather_air,
    ),
    ZotaNumberEntityDescription(
        key="tcorr_room",
        translation_key="tcorr_room",
        name="Коррекция датчика воздуха",
        icon="mdi:thermometer-lines",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=-5,
        native_max_value=5,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.misc.tcorr_room,
        set_fn=_set_tcorr_room,
        min_fn=lambda s: -s.misc.tcorr_limit,
        max_fn=lambda s: s.misc.tcorr_limit,
    ),
    ZotaNumberEntityDescription(
        key="tcorr_outdoor",
        translation_key="tcorr_outdoor",
        name="Коррекция датчика улицы",
        icon="mdi:thermometer-lines",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=-5,
        native_max_value=5,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.misc.tcorr_outdoor,
        set_fn=_set_tcorr_outdoor,
        min_fn=lambda s: -s.misc.tcorr_limit,
        max_fn=lambda s: s.misc.tcorr_limit,
    ),
    ZotaNumberEntityDescription(
        key="pump_timeout",
        translation_key="pump_timeout",
        name="Таймаут выключения насоса",
        icon="mdi:pump",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        native_min_value=PUMP_TOUT_MIN + 1,
        native_max_value=PUMP_TOUT_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.misc.pump_timeout or None,
        set_fn=_set_pump_tout,
    ),
    ZotaNumberEntityDescription(
        key="low_water_warn",
        translation_key="low_water_warn",
        name="Порог низкой температуры",
        icon="mdi:thermometer-alert",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=LOW_WATER_WARN_MIN,
        native_max_value=LOW_WATER_WARN_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.misc.low_water_warn,
        set_fn=_set_low_water_warn,
    ),
    # --- термостат: рабочий день (2 интервала) ---
    ZotaNumberEntityDescription(
        key="tm_workday_temp",
        device_group="thermostat",
        translation_key="tm_workday_temp",
        name="Термостат (рабочий день): температура",
        icon="mdi:thermometer",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=AIR_MIN,
        native_max_value=AIR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.t_air_workday,
        set_fn=_tm_setter(lambda tm, v: setattr(tm, "t_air_workday", int(v))),
    ),
    ZotaNumberEntityDescription(
        key="tm_workday_begin1",
        device_group="thermostat",
        translation_key="tm_workday_begin1",
        name="Термостат (рабочий день): начало 1",
        icon="mdi:clock-start",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.HOURS,
        native_min_value=HOUR_MIN,
        native_max_value=HOUR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.periods_workday[0][0] if s.thermostat.periods_workday else None,
        set_fn=_tm_setter(lambda tm, v: tm.periods_workday.__setitem__(0, (int(v), tm.periods_workday[0][1]))),
    ),
    ZotaNumberEntityDescription(
        key="tm_workday_end1",
        device_group="thermostat",
        translation_key="tm_workday_end1",
        name="Термостат (рабочий день): конец 1",
        icon="mdi:clock-end",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.HOURS,
        native_min_value=HOUR_MIN,
        native_max_value=HOUR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.periods_workday[0][1] if s.thermostat.periods_workday else None,
        set_fn=_tm_setter(lambda tm, v: tm.periods_workday.__setitem__(0, (tm.periods_workday[0][0], int(v)))),
    ),
    ZotaNumberEntityDescription(
        key="tm_workday_begin2",
        device_group="thermostat",
        translation_key="tm_workday_begin2",
        name="Термостат (рабочий день): начало 2",
        icon="mdi:clock-start",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.HOURS,
        native_min_value=HOUR_MIN,
        native_max_value=HOUR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.periods_workday[1][0] if len(s.thermostat.periods_workday) > 1 else None,
        set_fn=_tm_setter(lambda tm, v: tm.periods_workday.__setitem__(1, (int(v), tm.periods_workday[1][1]))),
    ),
    ZotaNumberEntityDescription(
        key="tm_workday_end2",
        device_group="thermostat",
        translation_key="tm_workday_end2",
        name="Термостат (рабочий день): конец 2",
        icon="mdi:clock-end",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.HOURS,
        native_min_value=HOUR_MIN,
        native_max_value=HOUR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.periods_workday[1][1] if len(s.thermostat.periods_workday) > 1 else None,
        set_fn=_tm_setter(lambda tm, v: tm.periods_workday.__setitem__(1, (tm.periods_workday[1][0], int(v)))),
    ),
    # --- термостат: выходной (1 интервал) ---
    ZotaNumberEntityDescription(
        key="tm_holiday_temp",
        device_group="thermostat",
        translation_key="tm_holiday_temp",
        name="Термостат (выходной): температура",
        icon="mdi:thermometer",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=AIR_MIN,
        native_max_value=AIR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.t_air_holiday,
        set_fn=_tm_setter(lambda tm, v: setattr(tm, "t_air_holiday", int(v))),
    ),
    ZotaNumberEntityDescription(
        key="tm_holiday_begin",
        device_group="thermostat",
        translation_key="tm_holiday_begin",
        name="Термостат (выходной): начало",
        icon="mdi:clock-start",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.HOURS,
        native_min_value=HOUR_MIN,
        native_max_value=HOUR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.periods_holiday[0][0] if s.thermostat.periods_holiday else None,
        set_fn=_tm_setter(lambda tm, v: tm.periods_holiday.__setitem__(0, (int(v), tm.periods_holiday[0][1]))),
    ),
    ZotaNumberEntityDescription(
        key="tm_holiday_end",
        device_group="thermostat",
        translation_key="tm_holiday_end",
        name="Термостат (выходной): конец",
        icon="mdi:clock-end",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.HOURS,
        native_min_value=HOUR_MIN,
        native_max_value=HOUR_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.thermostat.periods_holiday[0][1] if s.thermostat.periods_holiday else None,
        set_fn=_tm_setter(lambda tm, v: tm.periods_holiday.__setitem__(0, (tm.periods_holiday[0][0], int(v)))),
    ),
    ZotaNumberEntityDescription(
        key="pid_setpoint",
        translation_key="pid_setpoint",
        name="Заданная температура (ПИД)",
        icon="mdi:thermometer-check",
        device_group="pid",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=AIR_MIN,
        native_max_value=AIR_MAX,
        native_step=0.1,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=lambda d: d.regulator.pid.params.setpoint,
        set_fn=_set_pid_setpoint,
    ),
    ZotaNumberEntityDescription(
        key="pid_kp",
        translation_key="pid_kp",
        name="ПИД: Kp",
        icon="mdi:chart-line",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_min_value=0,
        native_max_value=10,
        native_step=0.1,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("kp"),
        set_fn=_pid_param_setter("kp"),
    ),
    ZotaNumberEntityDescription(
        key="pid_ki",
        translation_key="pid_ki",
        name="ПИД: Ki",
        icon="mdi:chart-areaspline",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_min_value=0,
        native_max_value=1,
        native_step=0.0001,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("ki"),
        set_fn=_pid_param_setter("ki"),
    ),
    ZotaNumberEntityDescription(
        key="pid_kd",
        translation_key="pid_kd",
        name="ПИД: Kd",
        icon="mdi:chart-bell-curve",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_min_value=0,
        native_max_value=300,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("kd"),
        set_fn=_pid_param_setter("kd"),
    ),
    ZotaNumberEntityDescription(
        key="pid_min_hold",
        translation_key="pid_min_hold",
        name="ПИД: интервал вкл/выкл",
        icon="mdi:timer-outline",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        native_min_value=0,
        native_max_value=3600,
        native_step=10,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("min_hold"),
        set_fn=_pid_param_setter("min_hold", int),
    ),

    ZotaNumberEntityDescription(
        key="pid_water_sp_min",
        translation_key="pid_water_sp_min",
        name="ПИД: мин. уставка воды",
        icon="mdi:thermometer-low",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=WATER_MIN,
        native_max_value=WATER_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("water_sp_min"),
        set_fn=_pid_param_setter("water_sp_min"),
    ),
    ZotaNumberEntityDescription(
        key="pid_water_sp_max",
        translation_key="pid_water_sp_max",
        name="ПИД: макс. уставка воды",
        icon="mdi:thermometer-high",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=WATER_MIN,
        native_max_value=WATER_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("water_sp_max"),
        set_fn=_pid_param_setter("water_sp_max"),
    ),

    ZotaNumberEntityDescription(
        key="pid_sp_write_interval",
        translation_key="pid_sp_write_interval",
        name="ПИД: интервал записи уставки",
        icon="mdi:timer-outline",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        native_min_value=60,
        native_max_value=3600,
        native_step=30,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("sp_write_interval"),
        set_fn=_pid_param_setter("sp_write_interval"),
    ),
    ZotaNumberEntityDescription(
        key="pid_sp_write_min_interval",
        translation_key="pid_sp_write_min_interval",
        name="ПИД: быстрый интервал записи",
        icon="mdi:timer-fast",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        native_min_value=60,
        native_max_value=3600,
        native_step=30,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("sp_write_min_interval"),
        set_fn=_pid_param_setter("sp_write_min_interval"),
    ),
    ZotaNumberEntityDescription(
        key="pid_sp_write_min_delta",
        translation_key="pid_sp_write_min_delta",
        name="ПИД: порог большого изменения",
        icon="mdi:thermometer-alert",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=0.1,
        native_max_value=20,
        native_step=0.5,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_pid_param_value("sp_write_min_delta"),
        set_fn=_pid_param_setter("sp_write_min_delta"),
    ),

    ZotaNumberEntityDescription(
        key="pid_weather_horizon",
        translation_key="pid_weather_horizon",
        name="ПИД: горизонт прогноза",
        icon="mdi:weather-cloudy-clock",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTime.HOURS,
        native_min_value=0,
        native_max_value=6,
        native_step=0.5,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_reg_value("weather_horizon"),
        set_fn=_reg_setter("weather_horizon"),
    ),
    ZotaNumberEntityDescription(
        key="pid_weather_coeff",
        translation_key="pid_weather_coeff",
        name="ПИД: коэффициент погодной компенсации",
        icon="mdi:weather-snowy",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement="ступени/°C",
        native_min_value=0,
        native_max_value=0.5,
        native_step=0.01,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_reg_value("weather_coeff"),
        set_fn=_reg_setter("weather_coeff"),
    ),
    ZotaNumberEntityDescription(
        key="pid_weather_balance",
        translation_key="pid_weather_balance",
        name="ПИД: балансная температура",
        icon="mdi:thermometer-lines",
        entity_category=EntityCategory.CONFIG,
        device_group="pid",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=0,
        native_max_value=30,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: None,
        value_data_fn=_reg_value("weather_balance"),
        set_fn=_reg_setter("weather_balance"),
    ),
)




async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux number entities."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(ZotaLuxNumber(data, d) for d in NUMBERS)


class ZotaLuxNumber(ZotaLuxEntity, NumberEntity):
    """Writable parameter of the boiler."""

    entity_description: ZotaNumberEntityDescription

    def __init__(
        self, data: ZotaLuxHassData, description: ZotaNumberEntityDescription
    ) -> None:
        super().__init__(data, description.device_group)
        self.entity_description = description
        self._attr_unique_id = f"{data.unique_id}_{description.key}"

    @property
    def native_min_value(self) -> float:
        if self.entity_description.min_fn:
            return self.entity_description.min_fn(self.data.state)
        return self.entity_description.native_min_value  # type: ignore[return-value]

    @property
    def native_max_value(self) -> float:
        if self.entity_description.max_fn:
            return self.entity_description.max_fn(self.data.state)
        return self.entity_description.native_max_value  # type: ignore[return-value]

    @property
    def native_step(self) -> float:
        if self.entity_description.step_fn:
            return self.entity_description.step_fn(self.data.state)
        return self.entity_description.native_step  # type: ignore[return-value]

    @property
    def native_value(self) -> float | None:
        if self.entity_description.value_data_fn:
            return self.entity_description.value_data_fn(self.data)
        return self.entity_description.value_fn(self.data.state)

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.entity_description.set_fn(self.data, value)
        except (ZotaProtocolError, IndexError) as err:
            raise HomeAssistantError(f"Не удалось записать значение: {err}") from err
        await self.data.coordinator.async_request_refresh()
