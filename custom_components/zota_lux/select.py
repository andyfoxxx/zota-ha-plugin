"""Select entities for ZOTA Lux (thermostat mode, regulation mode)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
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
        weather_air=state.weather.air_ust,
        thermostat_mode=state.states.thermostat_mode,
    )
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
        [ZotaLuxSelect(data, d) for d in SELECTS] + [ZotaPidSensorSelect(data)]
    )


class ZotaPidSensorSelect(ZotaLuxEntity, SelectEntity):
    """Выбор датчика температуры для ПИД прямо из устройства котла.

    В списке — все температурные датчики Home Assistant.
    """

    _attr_name = "ПИД: датчик температуры"
    _attr_translation_key = "pid_sensor"
    _attr_icon = "mdi:thermometer"
    _attr_device_group = "pid"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data, "pid")
        self._attr_unique_id = f"{data.unique_id}_pid_sensor"

    @property
    def options(self) -> list[str]:
        """Все датчики температуры, доступные в HA."""
        out: list[str] = []
        for ent_id in self.hass.states.async_entity_ids("sensor"):
            state = self.hass.states.get(ent_id)
            if state is not None and state.attributes.get("device_class") == "temperature":
                out.append(ent_id)
        return sorted(out)

    @property
    def current_option(self) -> str | None:
        return self.data.regulator.pid_sensor

    async def async_select_option(self, option: str) -> None:
        self.data.regulator.pid_sensor = option
        self.data.regulator.pid.reset()
        self.data.save_pid_options()
        self.async_write_ha_state()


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
