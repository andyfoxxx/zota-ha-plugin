"""Select entities for ZOTA Lux (thermostat mode, regulation mode)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry, device_registry, entity_registry
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZotaLuxHassData
from .api import ZotaProtocolError
from .api.model import ZotaState
from .const import DOMAIN
from .entity import ZotaLuxEntity
from .regulator import RegulationMode

# Define$ThermostatMode
THERMOSTAT_MODES = {
    "nu": 0,  # термостат отключён
    "workday": 1,  # рабочий день
    "holiday": 2,  # выходной
    "week": 3,  # неделя
    "total": 4,  # общий
}
THERMOSTAT_MODE_NAMES = {v: k for k, v in THERMOSTAT_MODES.items()}

# Define$Control — режим регулирования (MiscCfg.fineRegul)
REGULATION_MODES = {"hard": 0, "soft": 1}


@dataclass(frozen=True, kw_only=True)
class ZotaSelectEntityDescription(SelectEntityDescription):
    """Select bound to :class:`ZotaState` and a client setter."""

    value_fn: Callable[[ZotaState], str | None] | None = None
    value_data_fn: Callable[[ZotaLuxHassData], str | None] | None = None
    set_fn: Callable[[ZotaLuxHassData, str], Awaitable[None]]
    device_group: str | None = None


async def _set_thermostat_mode(data: ZotaLuxHassData, option: str) -> None:
    tm = await data.client.get_tmstate()
    tm.mode = THERMOSTAT_MODES[option]
    await data.client.set_thermostat(tm)


async def _set_regulation_mode(data: ZotaLuxHassData, option: str) -> None:
    from .switch import _misc_byte  # локальный импорт, чтобы не дублировать

    value = _misc_byte(data.state)
    if REGULATION_MODES[option]:
        value |= 0x02
    else:
        value &= ~0x02
    data.state.misc.fine_regulation = bool(REGULATION_MODES[option])
    await data.client.set_misc_cfg(value)


async def _set_regulation_source(data: ZotaLuxHassData, option: str) -> None:
    """Смена способа регулирования температуры."""
    state = data.state
    await data.regulator.set_mode(
        RegulationMode(option),
        weather_coeff=state.weather.coeff,
        weather_air=state.weather.air_ust_raw,
        thermostat_mode=state.states.thermostat_mode,
    )
    data.save_pid_options()


async def _set_weather_source(data: ZotaLuxHassData, option: str) -> None:
    """Источник погоды для компенсации: прогноз или текущий датчик котла."""
    if option not in ("forecast", "outdoor"):
        raise HomeAssistantError(f"Неизвестный источник: {option}")
    data.regulator.weather_source = option
    data.save_pid_options()


async def _set_weather_aggregation(data: ZotaLuxHassData, option: str) -> None:
    """Объединение источников прогноза: первый, среднее или медиана."""
    if option not in ("first", "mean", "median"):
        raise HomeAssistantError(f"Неизвестный режим объединения: {option}")
    data.regulator.weather_aggregation = option
    data.save_pid_options()


SELECTS: tuple[ZotaSelectEntityDescription, ...] = (
    ZotaSelectEntityDescription(
        key="regulation_source",
        translation_key="regulation_source",
        name="Способ регулирования температуры",
        icon="mdi:tune",
        options=[m.value for m in RegulationMode],
        value_fn=lambda s: None,
        value_data_fn=lambda d: d.regulator.mode.value,
        set_fn=_set_regulation_source,
    ),
    ZotaSelectEntityDescription(
        key="weather_source",
        translation_key="weather_source",
        name="ПИД: источник погоды",
        icon="mdi:weather-cloudy",
        device_group="pid",
        entity_category=EntityCategory.CONFIG,
        options=["forecast", "outdoor"],
        value_fn=lambda s: None,
        value_data_fn=lambda d: d.regulator.weather_source,
        set_fn=_set_weather_source,
    ),
    ZotaSelectEntityDescription(
        key="weather_aggregation",
        translation_key="weather_aggregation",
        name="ПИД: объединение источников",
        icon="mdi:weather-cloudy-alert",
        device_group="pid",
        entity_category=EntityCategory.CONFIG,
        options=["first", "mean", "median"],
        value_fn=lambda s: None,
        value_data_fn=lambda d: d.regulator.weather_aggregation,
        set_fn=_set_weather_aggregation,
    ),
    ZotaSelectEntityDescription(
        key="thermostat_mode",
        translation_key="thermostat_mode",
        name="Режим термостата",
        icon="mdi:thermostat",
        device_group="thermostat",
        options=list(THERMOSTAT_MODES),
        value_fn=lambda s: THERMOSTAT_MODE_NAMES.get(s.states.thermostat_mode),
        set_fn=_set_thermostat_mode,
    ),
    ZotaSelectEntityDescription(
        key="regulation_mode",
        translation_key="regulation_mode",
        name="Режим регулирования",
        icon="mdi:tune-vertical",
        entity_category=EntityCategory.CONFIG,
        options=list(REGULATION_MODES),
        value_fn=lambda s: "soft" if s.misc.fine_regulation else "hard",
        set_fn=_set_regulation_mode,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux select entities."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [ZotaLuxSelect(data, d) for d in SELECTS]
        + [ZotaPidSensorSelect(data), ZotaWeatherEntitySelect(data)]
    )


class ZotaPidSensorSelect(ZotaLuxEntity, SelectEntity):
    """Выбор датчика температуры для ПИД прямо из устройства котла.

    В списке — понятные имена («Устройство · Датчик»), а не entity_id.
    """

    _attr_name = "ПИД: датчик температуры"
    _attr_translation_key = "pid_sensor"
    _attr_icon = "mdi:thermometer"
    _attr_device_group = "pid"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data, "pid")
        self._attr_unique_id = f"{data.unique_id}_pid_sensor"

    def _sensors(self) -> list[tuple[str, str]]:
        """Пары (читаемая подпись, entity_id) для температурных датчиков.

        Подпись: «Помещение · Устройство · Датчик».
        """
        ent_reg = entity_registry.async_get(self.hass)
        dev_reg = device_registry.async_get(self.hass)
        area_reg = area_registry.async_get(self.hass)

        items: list[tuple[str, str]] = []
        for entry in ent_reg.entities.values():
            if entry.domain != "sensor" or entry.disabled_by is not None:
                continue
            state = self.hass.states.get(entry.entity_id)
            dev_class = entry.original_device_class or (
                state.attributes.get("device_class") if state else None
            )
            if dev_class != "temperature":
                continue

            name = entry.name or entry.original_name or entry.entity_id
            device = dev_reg.async_get(entry.device_id) if entry.device_id else None
            dev_name = (device.name_by_user or device.name or "") if device else ""

            # помещение: сначала у сущности, затем у устройства
            area_name = ""
            area_id = entry.area_id or (device.area_id if device else None)
            if area_id:
                area = area_reg.async_get_area(area_id)
                if area is not None:
                    area_name = area.name

            parts: list[str] = []
            if area_name:
                parts.append(area_name)
            if dev_name and dev_name != name:
                parts.append(dev_name)
            parts.append(name)
            label = " · ".join(parts)

            items.append((label, entry.entity_id))

        # подписи должны быть уникальными для select
        seen: dict[str, int] = {}
        out: list[tuple[str, str]] = []
        for label, eid in sorted(items):
            count = seen.get(label, 0)
            seen[label] = count + 1
            if count:
                label = f"{label} ({count + 1})"
            out.append((label, eid))
        return out

    @property
    def options(self) -> list[str]:
        return [label for label, _ in self._sensors()]

    @property
    def current_option(self) -> str | None:
        sensor = self.data.regulator.pid_sensor
        for label, eid in self._sensors():
            if eid == sensor:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        for label, eid in self._sensors():
            if label == option:
                self.data.regulator.pid_sensor = eid
                self.data.regulator.pid.reset()
                self.data.save_pid_options()
                self.async_write_ha_state()
                return
        raise HomeAssistantError(f"Датчик «{option}» не найден")


class ZotaWeatherEntitySelect(ZotaLuxEntity, SelectEntity):
    """Выбор погодной сущности для прогноза ПИД: «авто» или конкретная.

    Список — понятные имена сущностей (как у выбора датчика ПИД).
    """

    _attr_name = "ПИД: погодная сущность"
    _attr_translation_key = "weather_entity"
    _attr_icon = "mdi:weather-cloudy"
    _attr_device_group = "pid"
    _attr_entity_category = EntityCategory.CONFIG

    _AUTO_LABEL = "Авто (первая рабочая)"

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data, "pid")
        self._attr_unique_id = f"{data.unique_id}_pid_weather_entity"

    def _items(self) -> list[tuple[str, str]]:
        """Пары (читаемая подпись, entity_id); первая — «авто»."""
        ent_reg = entity_registry.async_get(self.hass)
        rest: list[tuple[str, str]] = []
        for entry in ent_reg.entities.values():
            if entry.domain != "weather" or entry.disabled_by is not None:
                continue
            name = entry.name or entry.original_name or entry.entity_id
            rest.append((name, entry.entity_id))

        # подписи должны быть уникальными для select
        seen: dict[str, int] = {}
        out: list[tuple[str, str]] = [(self._AUTO_LABEL, "auto")]
        for label, eid in sorted(rest):
            count = seen.get(label, 0)
            seen[label] = count + 1
            if count:
                label = f"{label} ({count + 1})"
            out.append((label, eid))
        return out

    @property
    def options(self) -> list[str]:
        return [label for label, _ in self._items()]

    @property
    def current_option(self) -> str | None:
        want = self.data.regulator.weather_entity or "auto"
        for label, eid in self._items():
            if eid == want:
                return label
        return self._AUTO_LABEL

    async def async_select_option(self, option: str) -> None:
        for label, eid in self._items():
            if label == option:
                self.data.regulator.weather_entity = eid
                self.data.save_pid_options()
                self.async_write_ha_state()
                return
        raise HomeAssistantError(f"Сущность «{option}» не найдена")


class ZotaLuxSelect(ZotaLuxEntity, SelectEntity):
    """Selectable option of the boiler."""

    entity_description: ZotaSelectEntityDescription

    def __init__(
        self, data: ZotaLuxHassData, description: ZotaSelectEntityDescription
    ) -> None:
        super().__init__(data, description.device_group)
        self.entity_description = description
        self._attr_unique_id = f"{data.unique_id}_{description.key}"

    @property
    def current_option(self) -> str | None:
        if self.entity_description.value_data_fn:
            return self.entity_description.value_data_fn(self.data)
        return self.entity_description.value_fn(self.data.state)

    async def async_select_option(self, option: str) -> None:
        try:
            await self.entity_description.set_fn(self.data, option)
        except (ZotaProtocolError, KeyError) as err:
            raise HomeAssistantError(f"Не удалось записать значение: {err}") from err
        await self.data.coordinator.async_request_refresh()
