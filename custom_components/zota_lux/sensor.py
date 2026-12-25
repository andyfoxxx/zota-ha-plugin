"""Sensor entities for ZOTA Lux."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import ZotaLuxHassData
from .api.model import ZotaState
from .climate import _read_sensor_temp
from .const import DOMAIN
from .entity import ZotaLuxEntity

THERMOSTAT_MODES = {0: "nu", 1: "workday", 2: "holiday", 3: "week", 4: "total"}


@dataclass(frozen=True, kw_only=True)
class ZotaSensorEntityDescription(SensorEntityDescription):
    """Sensor description bound to a :class:`ZotaState` field."""

    value_fn: Callable[[ZotaState], StateType] | None = None
    value_data_fn: Callable[[ZotaLuxHassData], StateType] | None = None
    attrs_fn: Callable[[ZotaLuxHassData], dict] | None = None
    device_group: str | None = None


SENSORS: tuple[ZotaSensorEntityDescription, ...] = (
    ZotaSensorEntityDescription(
        key="coolant_temp",
        translation_key="coolant_temp",
        name="Температура теплоносителя",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: s.temperatures.coolant,
    ),
    ZotaSensorEntityDescription(
        key="room_temp",
        translation_key="room_temp",
        name="Температура помещения",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: s.temperatures.room,
    ),
    ZotaSensorEntityDescription(
        key="outdoor_temp",
        translation_key="outdoor_temp",
        name="Температура на улице",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: s.temperatures.outdoor,
    ),
    ZotaSensorEntityDescription(
        key="weather_setpoint",
        translation_key="weather_setpoint",
        name="Уставка по погоде",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.setpoints.weather,
    ),
    ZotaSensorEntityDescription(
        key="power_current",
        translation_key="power_current",
        name="Текущая мощность",
        icon="mdi:flash",
        native_unit_of_measurement="kW",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: round(
            s.states.power_stage * (s.info.power_kw or 9.0) / 3, 1
        ),
    ),
    ZotaSensorEntityDescription(
        key="power_stage",
        translation_key="power_stage",
        name="Активные ступени",
        icon="mdi:stairs",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda s: f"{s.states.power_stage}/{s.states.power_stages_total}",
    ),
    ZotaSensorEntityDescription(
        key="boiler_firmware",
        translation_key="boiler_firmware",
        name="Прошивка котла",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda s: s.info.firmware,
    ),
    ZotaSensorEntityDescription(
        key="boiler_power",
        translation_key="boiler_power",
        name="Номинальная мощность",
        icon="mdi:flash",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement="kW",
        value_fn=lambda s: s.info.power_kw or None,
    ),
    ZotaSensorEntityDescription(
        key="boiler_datetime",
        translation_key="boiler_datetime",
        name="Часы котла",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_registry_enabled_default=False,
        value_fn=lambda s: (
            f"{s.datetime.year:04d}-{s.datetime.month:02d}-{s.datetime.day:02d}"
            f"T{s.datetime.hour:02d}:{s.datetime.minute:02d}:{s.datetime.second:02d}"
            if s.datetime.year > 2000
            else None
        ),
    ),
    ZotaSensorEntityDescription(
        key="pid_output",
        translation_key="pid_output",
        name="ПИД: требуемая мощность",
        icon="mdi:sine-wave",
        device_group="pid",
        native_unit_of_measurement="kW",
        state_class=SensorStateClass.MEASUREMENT,
        value_data_fn=lambda d: round(
            d.regulator.pid.state.output * (d.state.info.power_kw or 9.0) / 3, 2
        ),
    ),
    ZotaSensorEntityDescription(
        key="pid_sensor_temp",
        translation_key="pid_sensor_temp",
        name="ПИД: температура регулирования",
        icon="mdi:thermometer-check",
        device_group="pid",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_data_fn=lambda d: _read_sensor_temp(d, d.regulator.pid_sensor),
    ),
    ZotaSensorEntityDescription(
        key="pid_autotune_status",
        translation_key="pid_autotune_status",
        name="ПИД: автоподбор",
        icon="mdi:auto-fix",
        device_group="pid",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_data_fn=lambda d: d.regulator.tune_status,
        attrs_fn=lambda d: d.regulator.tune_info,
    ),
    ZotaSensorEntityDescription(
        key="pid_weather_status",
        translation_key="pid_weather_status",
        name="ПИД: погодная компенсация",
        icon="mdi:weather-cloudy-clock",
        device_group="pid",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_data_fn=lambda d: d.regulator.weather_diag.get("forecast_temp"),
        attrs_fn=lambda d: {
            **d.regulator.weather_diag,
            "mode": d.regulator.weather_source,
            "entity": d.regulator.weather_entity,
            "coeff": d.regulator.weather_coeff,
            "balance": d.regulator.weather_balance,
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux sensors from a config entry."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(ZotaLuxSensor(data, d) for d in SENSORS)


class ZotaLuxSensor(ZotaLuxEntity, SensorEntity):
    """Sensor backed by one ZotaState field."""

    entity_description: ZotaSensorEntityDescription

    def __init__(
        self, data: ZotaLuxHassData, description: ZotaSensorEntityDescription
    ) -> None:
        super().__init__(data, description.device_group)
        self.entity_description = description
        self._attr_unique_id = f"{data.unique_id}_{description.key}"

    @property
    def native_value(self) -> StateType:
        if self.entity_description.value_data_fn:
            return self.entity_description.value_data_fn(self.data)
        return self.entity_description.value_fn(self.data.state)

    @property
    def extra_state_attributes(self) -> dict | None:
        if self.entity_description.attrs_fn:
            return self.entity_description.attrs_fn(self.data)
        return None
