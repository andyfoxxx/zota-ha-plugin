"""ZOTA Lux (ZOTA LAN) integration for Home Assistant."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.device_registry import DeviceInfo

from .api import ZotaClient, ZotaConnectionError, ZotaState
from .const import (
    CONF_BOILER_ID,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    DEFAULT_MODEL,
    DEFAULT_TCP_PORT,
    DOMAIN,
    MANUFACTURER,
)
from .coordinator import ZotaLuxCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.EVENT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


@dataclass
class ZotaLuxHassData:
    """Runtime data of one config entry."""

    client: ZotaClient
    coordinator: ZotaLuxCoordinator
    unique_id: str
    device_info: DeviceInfo

    @property
    def state(self) -> ZotaState:
        return self.coordinator.data


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ZOTA Lux from a config entry."""
    client = ZotaClient(
        host=entry.data[CONF_HOST],
        port=entry.data.get(CONF_PORT, DEFAULT_TCP_PORT),
        boiler_id=entry.data.get(CONF_BOILER_ID, ""),
        password=entry.data.get(CONF_PASSWORD, ""),
    )

    try:
        await client.connect()
        state = await client.update()
    except ZotaConnectionError as err:
        raise ConfigEntryNotReady(
            f"Модуль {client.host}:{client.port} недоступен: {err}"
        ) from err

    coordinator = ZotaLuxCoordinator(hass, entry, client)
    coordinator.async_set_updated_data(state)

    unique_id = entry.unique_id or entry.entry_id
    model = DEFAULT_MODEL
    if state.info.power_kw:
        model = f"{DEFAULT_MODEL} {state.info.power_kw:g} кВт"
    device_info = DeviceInfo(
        identifiers={(DOMAIN, unique_id)},
        name=state.info.name or DEFAULT_MODEL,
        manufacturer=MANUFACTURER,
        model=model,
        sw_version=state.info.firmware or None,
        configuration_url=f"http://{client.host}/",
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = ZotaLuxHassData(
        client=client,
        coordinator=coordinator,
        unique_id=unique_id,
        device_info=device_info,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        data: ZotaLuxHassData = hass.data[DOMAIN].pop(entry.entry_id)
        await data.client.close()
    return unload_ok
