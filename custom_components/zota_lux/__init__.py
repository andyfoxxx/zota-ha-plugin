"""ZOTA Lux (ZOTA LAN) integration for Home Assistant."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.components import persistent_notification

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
from .forecast import forecast_temp, order_weather_entities
from .regulator import RegulationManager, RegulationMode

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

OPT_REGULATION_MODE = "regulation_mode"
OPT_PID_SENSOR = "pid_sensor"
OPT_PID_SETPOINT = "pid_setpoint"
OPT_PID_KP = "pid_kp"
OPT_PID_KI = "pid_ki"
OPT_PID_KD = "pid_kd"
OPT_PID_MIN_HOLD = "pid_min_hold"
OPT_PID_WATER_SP_MIN = "pid_water_sp_min"
OPT_PID_WATER_SP_MAX = "pid_water_sp_max"
OPT_PID_WEATHER_ENABLED = "pid_weather_enabled"
OPT_PID_WEATHER_SOURCE = "pid_weather_source"
OPT_PID_WEATHER_HORIZON = "pid_weather_horizon"
OPT_PID_WEATHER_COEFF = "pid_weather_coeff"
OPT_PID_WEATHER_BALANCE = "pid_weather_balance"


@dataclass
class ZotaLuxHassData:
    """Runtime data of one config entry."""

    client: ZotaClient
    coordinator: ZotaLuxCoordinator
    regulator: RegulationManager
    entry: ConfigEntry
    hass: HomeAssistant
    unique_id: str
    device_info: DeviceInfo

    @property
    def state(self) -> ZotaState:
        return self.coordinator.data

    def save_pid_options(self) -> None:
        """Persist regulation/PID settings into the config entry options."""
        p = self.regulator.pid.params
        options = {
            **self.entry.options,
            OPT_REGULATION_MODE: self.regulator.mode.value,
            OPT_PID_SENSOR: self.regulator.pid_sensor or "",
            OPT_PID_SETPOINT: p.setpoint,
            OPT_PID_KP: p.kp,
            OPT_PID_KI: p.ki,
            OPT_PID_KD: p.kd,
            OPT_PID_MIN_HOLD: p.min_hold,
            OPT_PID_WATER_SP_MIN: p.water_sp_min,
            OPT_PID_WATER_SP_MAX: p.water_sp_max,
            OPT_PID_WEATHER_ENABLED: self.regulator.weather_enabled,
            OPT_PID_WEATHER_SOURCE: self.regulator.weather_source,
            OPT_PID_WEATHER_HORIZON: self.regulator.weather_horizon,
            OPT_PID_WEATHER_COEFF: self.regulator.weather_coeff,
            OPT_PID_WEATHER_BALANCE: self.regulator.weather_balance,
        }
        self.hass.config_entries.async_update_entry(self.entry, options=options)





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

    # менеджер регулирования + PID
    regulator = RegulationManager(client)
    try:
        regulator.mode = RegulationMode(
            entry.options.get(OPT_REGULATION_MODE, RegulationMode.COOLANT)
        )
    except ValueError:
        regulator.mode = RegulationMode.COOLANT
    regulator.apply_pid_options(entry.options)

    coordinator = ZotaLuxCoordinator(hass, entry, client, regulator)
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
        regulator=regulator,
        entry=entry,
        hass=hass,
        unique_id=unique_id,
        device_info=device_info,
    )
    # сохранение ПИД-параметров (в т.ч. после автоподбора)
    data: ZotaLuxHassData = hass.data[DOMAIN][entry.entry_id]
    regulator.on_params_changed = data.save_pid_options

    # провайдер погоды для feedforward: прогноз первой погодной сущности,
    # которая реально его отдаёт (met.no, Open-Meteo и т.п., сервис
    # weather.get_forecasts); если прогноза нет — текущая температура улицы
    # из котла. Рабочая сущность запоминается, чтобы не перебирать заново.
    _fc: dict[str, Any] = {"entity_id": "", "warned": False}

    async def _forecast_provider(horizon_hours: float) -> float | None:
        state = data.state
        if horizon_hours <= 0:
            return state.temperatures.outdoor

        ids = [e for e in hass.states.async_entity_ids("weather")]
        states_map = {
            e: (st.state if (st := hass.states.get(e)) is not None else "")
            for e in ids
        }
        candidates = order_weather_entities(ids, states_map)
        cached = _fc["entity_id"]
        if cached in candidates:
            candidates.remove(cached)
            candidates.insert(0, cached)

        for entity_id in candidates:
            try:
                resp = await hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"type": "hourly", "entity_id": entity_id},
                    blocking=True,
                    return_response=True,
                )
            except Exception as err:  # noqa: BLE001 — источник один из многих
                _LOGGER.debug("ПИД: прогноз %s недоступен: %s", entity_id, err)
                continue
            entries = (resp.get(entity_id) or {}).get("forecast") or []
            temp = forecast_temp(entries, horizon_hours)
            if temp is not None:
                if cached != entity_id:
                    _LOGGER.info("ПИД: прогноз погоды беру из %s", entity_id)
                    _fc["entity_id"] = entity_id
                _fc["warned"] = False
                return temp

        # ни одна сущность не дала прогноз — работаем по текущей улице
        if not _fc["warned"]:
            _LOGGER.warning(
                "ПИД: погодный прогноз недоступен ни от одной сущности weather "
                "(met.no может отклонять запросы) — компенсация работает по "
                "текущей температуре улицы с датчика котла"
            )
            _fc["warned"] = True
        return state.temperatures.outdoor

    regulator.forecast_provider = _forecast_provider

    # уведомления о ходе автоподбора
    def _on_tune_event(title: str, message: str) -> None:
        persistent_notification.async_create(
            hass, message, title=f"ZOTA Lux: {title}", notification_id="zota_lux_pid_autotune"
        )

    regulator.on_tune_event = _on_tune_event

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        data: ZotaLuxHassData = hass.data[DOMAIN].pop(entry.entry_id)
        await data.client.close()
    return unload_ok
