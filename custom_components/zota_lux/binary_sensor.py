"""Binary sensors (alarm flags and outputs) for ZOTA Lux."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api.model import ZotaState
from .const import DOMAIN
from .entity import ZotaLuxEntity


@dataclass(frozen=True, kw_only=True)
class ZotaBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Binary sensor bound to a :class:`ZotaState` flag."""

    is_on_fn: Callable[[ZotaState], bool]


ALARMS: tuple[ZotaBinarySensorEntityDescription, ...] = (
    ZotaBinarySensorEntityDescription(
        key="alarm",
        translation_key="alarm",
        name="Авария",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.any_error,
    ),
    ZotaBinarySensorEntityDescription(
        key="heating",
        translation_key="heating",
        name="Нагрев",
        device_class=BinarySensorDeviceClass.HEAT,
        is_on_fn=lambda s: s.states.heating,
    ),
    ZotaBinarySensorEntityDescription(
        key="pump",
        translation_key="pump",
        name="Насос",
        icon="mdi:pump",
        is_on_fn=lambda s: s.states.pump,
    ),
    ZotaBinarySensorEntityDescription(
        key="overheat",
        translation_key="overheat",
        name="Перегрев теплоносителя",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.overheat,
    ),
    ZotaBinarySensorEntityDescription(
        key="critical_overheat",
        translation_key="critical_overheat",
        name="Критический перегрев",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.critical_overheat,
    ),
    ZotaBinarySensorEntityDescription(
        key="relay_overheat",
        translation_key="relay_overheat",
        name="Перегрев силовых реле",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.relay_overheat,
    ),
    ZotaBinarySensorEntityDescription(
        key="fuse_break",
        translation_key="fuse_break",
        name="Обрыв предохранителя",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.fuse_break,
    ),
    ZotaBinarySensorEntityDescription(
        key="no_coolant",
        translation_key="no_coolant",
        name="Неисправность датчика воды",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.water_sensor,
    ),
    ZotaBinarySensorEntityDescription(
        key="level_sensor",
        translation_key="level_sensor",
        name="Низкий уровень воды",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.level_sensor,
    ),
    ZotaBinarySensorEntityDescription(
        key="low_coolant_temp",
        translation_key="low_coolant_temp",
        name="Низкая температура теплоносителя",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.alarms.low_t_water,
    ),
    ZotaBinarySensorEntityDescription(
        key="outdoor_sensor_fault",
        translation_key="outdoor_sensor_fault",
        name="Датчик уличной температуры",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: s.alarms.o_air_sensor,
    ),
    ZotaBinarySensorEntityDescription(
        key="weather_active",
        translation_key="weather_active",
        name="Погодозависимое регулирование",
        icon="mdi:weather-partly-cloudy",
        is_on_fn=lambda s: s.states.weather_active,
    ),
    ZotaBinarySensorEntityDescription(
        key="external_off",
        translation_key="external_off",
        name="Внешнее отключение",
        icon="mdi:power-plug-off-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: s.states.external_off,
    ),
    ZotaBinarySensorEntityDescription(
        key="crash_relay",
        translation_key="crash_relay",
        name="Аварийное реле",
        icon="mdi:alert-octagon-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: s.states.crash_relay,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux binary sensors."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(ZotaLuxBinarySensor(data, d) for d in ALARMS)


class ZotaLuxBinarySensor(ZotaLuxEntity, BinarySensorEntity):
    """Alarm/state flag of the boiler."""

    entity_description: ZotaBinarySensorEntityDescription

    def __init__(
        self, data: ZotaLuxHassData, description: ZotaBinarySensorEntityDescription
    ) -> None:
        super().__init__(data)
        self.entity_description = description
        self._attr_unique_id = f"{data.unique_id}_{description.key}"

    @property
    def is_on(self) -> bool:
        return self.entity_description.is_on_fn(self.data.state)
