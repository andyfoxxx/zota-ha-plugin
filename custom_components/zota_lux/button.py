"""Button entities for ZOTA Lux."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import ZotaLuxHassData
from .api import ZotaProtocolError
from .const import DOMAIN
from .entity import ZotaLuxEntity

async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ZOTA Lux buttons."""
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [ZotaLuxSyncClockButton(data), ZotaPidAutotuneButton(data)]
    )


class ZotaPidAutotuneButton(ZotaLuxEntity, ButtonEntity):
    """Запуск/остановка реле-автоподбора ПИД.

    Нажатие запускает раскачку системы вокруг цели (2–6 часов), после чего
    Kp/Ki/Kd подставляются автоматически. Повторное нажатие отменяет подбор.
    """

    _attr_name = "ПИД: автоподбор"
    _attr_translation_key = "pid_autotune"
    _attr_icon = "mdi:auto-fix"
    _attr_device_group = "pid"

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data, "pid")
        self._attr_unique_id = f"{data.unique_id}_pid_autotune"

    async def async_press(self) -> None:
        regulator = self.data.regulator
        try:
            if regulator.autotuner is not None and regulator.autotuner.running:
                regulator.stop_autotune()
            else:
                regulator.start_autotune()
        except RuntimeError as err:
            raise HomeAssistantError(str(err)) from err
        self.data.save_pid_options()
        self.async_write_ha_state()


class ZotaLuxSyncClockButton(ZotaLuxEntity, ButtonEntity):
    """Синхронизировать часы котла с Home Assistant."""

    _attr_name = "Синхронизировать время"
    _attr_translation_key = "sync_clock"
    _attr_icon = "mdi:clock-check"

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data)
        self._attr_unique_id = f"{data.unique_id}_sync_clock"

    async def async_press(self) -> None:
        now = dt_util.now()
        try:
            await self.data.client.set_datetime(
                now.year, now.month, now.day, now.hour, now.minute, now.second
            )
        except ZotaProtocolError as err:
            raise HomeAssistantError(f"Не удалось записать время: {err}") from err
        await self.data.coordinator.async_request_refresh()
