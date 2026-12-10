"""Base entity for the ZOTA Lux integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import ZotaLuxHassData
from .const import DEFAULT_MODEL, DOMAIN, MANUFACTURER
from .coordinator import ZotaLuxCoordinator

# Группы-«блоки» сущностей: main / thermostat / weather / pid
GROUP_MAIN = "main"
GROUP_THERMOSTAT = "thermostat"
GROUP_WEATHER = "weather"
GROUP_PID = "pid"

GROUP_MODELS = {
    GROUP_THERMOSTAT: "Термостат",
    GROUP_WEATHER: "Погодозависимое регулирование",
    GROUP_PID: "PID-регулятор",
}


def device_info_for(data: ZotaLuxHassData, group: str) -> DeviceInfo:
    """Device info of the given entity group (sub-device of the boiler)."""
    if group in (GROUP_MAIN, None):
        return data.device_info
    uid = data.unique_id
    return DeviceInfo(
        identifiers={(DOMAIN, f"{uid}_{group}")},
        name=GROUP_MODELS[group],
        manufacturer=MANUFACTURER,
        model=f"{DEFAULT_MODEL} — {GROUP_MODELS[group]}",
        via_device=(DOMAIN, uid),
    )


class ZotaLuxEntity(CoordinatorEntity[ZotaLuxCoordinator]):
    """Entity bound to the shared ZOTA coordinator."""

    _attr_has_entity_name = True
    _attr_device_group = GROUP_MAIN

    def __init__(self, data: ZotaLuxHassData, group: str | None = None) -> None:
        super().__init__(data.coordinator)
        self.data = data
        self._attr_device_info = device_info_for(data, group or self._attr_device_group)

    @property
    def available(self) -> bool:
        return super().available and self.data.state.connected
