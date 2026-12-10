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
from .const import DOMAIN
from .entity import ZotaLuxEntity

THERMOSTAT_MODES = {0: "nu", 1: "workday", 2: "holiday", 3: "week", 4: "total"}


@dataclass(frozen=True, kw_only=True)
class ZotaSensorEntityDescription(SensorEntityDescription):
    """Sensor description bound to a :class:`ZotaState` field."""

    value_fn: Callable[[ZotaState], StateType]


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
        key="power_stage",
        translation_key="power_stage",
        name="Активные ступени",
        icon="mdi:stairs",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.states.power_stage,
    ),
    ZotaSensorEntityDescription(
        key="thermostat_mode",
        translation_key="thermostat_mode",
        name="Режим термостата",
        icon="mdi:thermostat",
        value_fn=lambda s: THERMOSTAT_MODES.get(s.states.thermostat_mode),
    ),
    ZotaSensorEntityDescription(
        key="weather_coeff",
        translation_key="weather_coeff",
        name="Коэффициент погодозависимого",
        icon="mdi:weather-snowy",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.weather.coeff,
    ),
    ZotaSensorEntityDescription(
        key="tcorr_room",
        translation_key="tcorr_room",
        name="Коррекция датчика воздуха",
        icon="mdi:thermometer-lines",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: s.misc.tcorr_room,
    ),
    ZotaSensorEntityDescription(
        key="tcorr_outdoor",
        translation_key="tcorr_outdoor",
        name="Коррекция датчика улицы",
        icon="mdi:thermometer-lines",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: s.misc.tcorr_outdoor,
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
        super().__init__(data)
        self.entity_description = description
        self._attr_unique_id = f"{data.unique_id}_{description.key}"

    @property
    def native_value(self) -> StateType:
        return self.entity_description.value_fn(self.data.state)
