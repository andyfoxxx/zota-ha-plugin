"""Base entity for the ZOTA Lux integration."""

from __future__ import annotations

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import ZotaLuxHassData
from .coordinator import ZotaLuxCoordinator


class ZotaLuxEntity(CoordinatorEntity[ZotaLuxCoordinator]):
    """Entity bound to the shared ZOTA coordinator."""

    _attr_has_entity_name = True

    def __init__(self, data: ZotaLuxHassData) -> None:
        super().__init__(data.coordinator)
        self.data = data
        self._attr_device_info = data.device_info

    @property
    def available(self) -> bool:
        return super().available and self.data.state.connected
