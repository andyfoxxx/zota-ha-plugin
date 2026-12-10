"""Base entity for the ZOTA Lux integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import ZotaLuxHassData
from .coordinator import ZotaLuxCoordinator

# Логические группы сущностей (для панелей дашборда); отдельные устройства
# больше не создаются — все сущности живут в устройстве котла.
GROUP_MAIN = "main"
GROUP_THERMOSTAT = "thermostat"
GROUP_WEATHER = "weather"
GROUP_PID = "pid"


def device_info_for(data: ZotaLuxHassData, group: str) -> DeviceInfo:
    """Device info for entities: всё в одном устройстве котла.

    Группы (thermostat/weather/pid) не создают отдельных устройств —
    сущности просто именуются по блокам и собираются в панели дашборда.
    """
    return data.device_info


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
