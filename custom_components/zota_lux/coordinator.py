"""Data update coordinator for ZOTA Lux."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ZotaClient, ZotaConnectionError, ZotaError, ZotaState
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class ZotaLuxCoordinator(DataUpdateCoordinator[ZotaState]):
    """Polls the ZOTA LAN module for the boiler state."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: ZotaClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} ({client.host})",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.client = client

    async def _async_update_data(self) -> ZotaState:
        try:
            return await self.client.update()
        except ZotaConnectionError as err:
            raise UpdateFailed(f"нет связи с модулем: {err}") from err
        except ZotaError as err:
            raise UpdateFailed(f"ошибка протокола: {err}") from err
