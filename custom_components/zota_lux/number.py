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
    POWER_MAX,
    POWER_MIN,
    PUMP_TOUT_MAX,
    PUMP_TOUT_MIN,
    WATER_MAX,
    WATER_MIN,
)
from .const import DOMAIN
from .entity import ZotaLuxEntity


@dataclass(frozen=True, kw_only=True)
class ZotaNumberEntityDescription(NumberEntityDescription):
    """Number bound to a :class:`ZotaState` field and a client setter."""

    value_fn: Callable[[ZotaState], float | None]
    set_fn: Callable[[ZotaLuxHassData, float], Awaitable[None]]


async def _set_coolant(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_coolant_setpoint(int(value))


async def _set_room(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_room_setpoint(int(value))


async def _set_power(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_power(int(value))


async def _set_pump_tout(data: ZotaLuxHassData, value: float) -> None:
    await data.client.set_pump_timeout(int(value))


async def _set_low_water_warn(data: ZotaLuxHassData, value: float) -> None:
    state = data.state
    await data.client.set_low_water_warn(
        state.misc.low_water_warn_enabled, int(value)
    )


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
        key="power_stages",
        translation_key="power_stages",
        name="Мощность",
        icon="mdi:stairs",
        native_min_value=POWER_MIN,
        native_max_value=POWER_MAX,
        native_step=1,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.states.power_set,
        set_fn=_set_power,
    ),
    ZotaNumberEntityDescription(
        key="pump_timeout",
        translation_key="pump_timeout",
        name="Таймаут насоса",
        icon="mdi:pump",
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        native_min_value=PUMP_TOUT_MIN,
        native_max_value=PUMP_TOUT_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda s: s.misc.pump_timeout,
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
        super().__init__(data)
        self.entity_description = description
        self._attr_unique_id = f"{data.unique_id}_{description.key}"

    @property
    def native_value(self) -> float | None:
        return self.entity_description.value_fn(self.data.state)

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.entity_description.set_fn(self.data, value)
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось записать значение: {err}") from err
        await self.data.coordinator.async_request_refresh()
