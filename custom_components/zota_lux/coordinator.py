"""Data update coordinator for ZOTA Lux."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ZotaClient, ZotaConnectionError, ZotaError, ZotaState
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN
from .regulator import RegulationManager, RegulationMode

_LOGGER = logging.getLogger(__name__)


class ZotaLuxCoordinator(DataUpdateCoordinator[ZotaState]):
    """Polls the ZOTA LAN module for the boiler state."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: ZotaClient,
        regulator: RegulationManager,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} ({client.host})",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.client = client
        self.regulator = regulator

    async def _async_update_data(self) -> ZotaState:
        try:
            state = await self.client.update()
        except ZotaConnectionError as err:
            raise UpdateFailed(f"нет связи с модулем: {err}") from err
        except ZotaError as err:
            raise UpdateFailed(f"ошибка протокола: {err}") from err

        # PID-регулятор: шаг после каждого опроса состояния
        if self.regulator.mode == RegulationMode.PID and self.regulator.pid_sensor:
            sensor_state = self.hass.states.get(self.regulator.pid_sensor)
            if sensor_state is not None and sensor_state.state not in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                try:
                    measurement = float(sensor_state.state)
                except ValueError:
                    _LOGGER.warning("ПИД: датчик %s вернул не число", self.regulator.pid_sensor)
                else:
                    try:
                        await self.regulator.pid_step(measurement)
                    except ZotaError as err:
                        _LOGGER.warning("ПИД: не удалось задать мощность: %s", err)
        return state
