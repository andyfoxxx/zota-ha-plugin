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
from .forecast import aggregate_temps, forecast_temp, order_weather_entities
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
OPT_PID_SP_WRITE_INTERVAL = "pid_sp_write_interval"
OPT_PID_SP_WRITE_MIN_INTERVAL = "pid_sp_write_min_interval"
OPT_PID_SP_WRITE_MIN_DELTA = "pid_sp_write_min_delta"
OPT_PID_WEATHER_ENABLED = "pid_weather_enabled"
OPT_PID_WEATHER_SOURCE = "pid_weather_source"
OPT_PID_WEATHER_HORIZON = "pid_weather_horizon"
OPT_PID_WEATHER_COEFF = "pid_weather_coeff"
OPT_PID_WEATHER_BALANCE = "pid_weather_balance"
OPT_PID_WEATHER_ENTITY = "pid_weather_entity"
OPT_PID_WEATHER_AGGREGATION = "pid_weather_aggregation"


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
            OPT_PID_SP_WRITE_INTERVAL: p.sp_write_interval,
            OPT_PID_SP_WRITE_MIN_INTERVAL: p.sp_write_min_interval,
            OPT_PID_SP_WRITE_MIN_DELTA: p.sp_write_min_delta,
            OPT_PID_WEATHER_ENABLED: self.regulator.weather_enabled,
            OPT_PID_WEATHER_SOURCE: self.regulator.weather_source,
            OPT_PID_WEATHER_HORIZON: self.regulator.weather_horizon,
            OPT_PID_WEATHER_COEFF: self.regulator.weather_coeff,
            OPT_PID_WEATHER_BALANCE: self.regulator.weather_balance,
            OPT_PID_WEATHER_ENTITY: self.regulator.weather_entity,
            OPT_PID_WEATHER_AGGREGATION: self.regulator.weather_aggregation,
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

    # провайдер погоды для feedforward: прогноз погодных сущностей (met.no,
    # Open-Meteo, Яндекс.Погода и т.п. — любые weather.* с weather.get_forecasts),
    # почасовой с откатом на дневной; режим «first» берёт первый рабочий
    # источник, «mean»/«median» — консенсус по нескольким. Если прогноза нет
    # ниоткуда — текущая температура улицы из котла. Всё пишется в
    # regulator.weather_diag для сенсора диагностики.
    _fc: dict[str, Any] = {"entity_id": "", "warned": False}

    async def _entity_forecast_temp(
        entity_id: str, horizon_hours: float
    ) -> tuple[float | None, str]:
        """Прогноз одной сущности: почасовой, при неудаче — дневной."""
        for ftype in ("hourly", "daily"):
            try:
                resp = await hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"type": ftype, "entity_id": entity_id},
                    blocking=True,
                    return_response=True,
                )
            except Exception as err:  # noqa: BLE001 — источник один из многих
                _LOGGER.debug("ПИД: прогноз %s (%s) недоступен: %s", entity_id, ftype, err)
                continue
            entries = (resp.get(entity_id) or {}).get("forecast") or []
            temp = forecast_temp(entries, horizon_hours)
            if temp is not None:
                return temp, ftype
        return None, ""

    async def _forecast_provider(horizon_hours: float) -> float | None:
        diag = regulator.weather_diag
        state = data.state
        if horizon_hours <= 0:
            diag.update(
                source="outdoor",
                sources=[],
                forecast_temp=state.temperatures.outdoor,
                horizon=0.0,
                aggregation="—",
                detail="текущая температура улицы",
            )
            return state.temperatures.outdoor

        ids = list(hass.states.async_entity_ids("weather"))
        states_map = {
            e: (st.state if (st := hass.states.get(e)) is not None else "")
            for e in ids
        }
        candidates = order_weather_entities(ids, states_map)

        # явно выбранная сущность — в приоритете (при сбое берём следующие)
        wanted = regulator.weather_entity
        if wanted and wanted != "auto" and wanted in candidates:
            candidates.remove(wanted)
            candidates.insert(0, wanted)

        how = regulator.weather_aggregation
        if how == "first" and _fc["entity_id"] in candidates:
            candidates.remove(_fc["entity_id"])
            candidates.insert(0, _fc["entity_id"])

        temps: list[float] = []
        sources: list[str] = []
        kinds: list[str] = []
        for entity_id in candidates[:6]:
            temp, ftype = await _entity_forecast_temp(entity_id, horizon_hours)
            if temp is None:
                continue
            if how == "first":
                temps, sources, kinds = [temp], [entity_id], [ftype]
                break
            temps.append(temp)
            sources.append(entity_id)
            kinds.append(ftype)

        if temps:
            agg_temp = aggregate_temps(temps, how)
            if how == "first" and _fc["entity_id"] != sources[0]:
                _LOGGER.info("ПИД: прогноз погоды беру из %s", sources[0])
                _fc["entity_id"] = sources[0]
            _fc["warned"] = False
            diag.update(
                source=(sources[0] if how == "first" else f"консенсус-{how}"),
                sources=sources,
                sources_temp={s: t for s, t in zip(sources, temps)},
                forecast_temp=agg_temp,
                horizon=horizon_hours,
                aggregation=how,
                detail=", ".join(
                    f"{s} [{k}] {t:+.1f}°C" for s, k, t in zip(sources, kinds, temps)
                ),
            )
            return agg_temp

        # ни одна сущность не дала прогноз — работаем по текущей улице
        if not _fc["warned"]:
            _LOGGER.warning(
                "ПИД: погодный прогноз недоступен ни от одной сущности weather "
                "(met.no может отклонять запросы) — компенсация работает по "
                "текущей температуре улицы с датчика котла"
            )
            _fc["warned"] = True
        diag.update(
            source="outdoor",
            sources=[],
            forecast_temp=state.temperatures.outdoor,
            horizon=horizon_hours,
            aggregation=how,
            detail="прогноз недоступен, датчик котла",
        )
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
