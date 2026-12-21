"""High-level async client for a ZOTA Lux boiler behind the ZOTA LAN module."""

from __future__ import annotations

import logging

from . import protocol as proto
from .exceptions import ZotaAuthError, ZotaConnectionError, ZotaProtocolError
from .model import (
    Alarms,
    BoilerInfo,
    DateTime,
    MiscConfig,
    Setpoints,
    States,
    Temperatures,
    ThermostatSchedule,
    WeatherConfig,
    ZotaState,
)
from .transport import ZotaTransport

_LOGGER = logging.getLogger(__name__)


def _state_from_data(data: proto.LuxData, info: BoilerInfo) -> ZotaState:
    """Map a parsed GET_BOILER_DATA payload onto the model."""
    state = ZotaState(info=info)
    state.connected = True

    state.temperatures = Temperatures(
        coolant=data.t_water,
        room=data.t_air,
        outdoor=data.t_o_air,
    )
    thermostat_air = None if data.thermostat_air == 0xFF else data.thermostat_air
    # 0xFF = «нет данных» (погодозависимое/термостат выключены)
    weather_ust = None if data.weather_ust == 0xFF else data.weather_ust
    weather_air = None if data.weather_air_ust == 0xFF else data.weather_air_ust
    state.setpoints = Setpoints(
        coolant=data.water_ust,
        room=data.air_ust,
        weather=weather_ust,
        thermostat=thermostat_air,
    )

    out = data.outputs
    state.states = States(
        heating=any(out.get(f"heater{i}") for i in (1, 2, 3)),
        pump=bool(out.get("pump")),
        heater1=bool(out.get("heater1")),
        heater2=bool(out.get("heater2")),
        heater3=bool(out.get("heater3")),
        crash_relay=bool(out.get("crash_relay")),
        external_off=bool(data.states.get("external_off")),
        weather_active=bool(data.states.get("weather_active")),
        power_stage=data.power_cur,
        power_set=data.power_ust,
        thermostat_mode=data.thermostat_mode,
        thermostat_active=bool(data.thermostat_active),
    )

    err = data.errors
    warn = data.warnings
    state.alarms = Alarms(
        error_flags=data.errors_raw,
        warning_flags=data.warnings_raw,
        overheat=bool(err.get("overheat")),
        fuse_break=bool(err.get("fuse_break")),
        water_sensor=bool(err.get("water_sensor")),
        level_sensor=bool(err.get("level_sensor")),
        relay_overheat=bool(err.get("relay_overheat")),
        critical_overheat=bool(err.get("critical_overheat")),
        low_t_water=bool(warn.get("low_t_water")),
        o_air_sensor=bool(warn.get("o_air_sensor")),
    )

    misc = data.misc
    state.weather = WeatherConfig(
        enabled=data.weather_coeff > 0,
        active=bool(data.states.get("weather_active")),
        coeff=data.weather_coeff,
        air_ust=weather_air,
        air_ust_raw=data.weather_air_ust,
    )
    state.misc = MiscConfig(
        use_on_delay=bool(misc.get("use_on_delay")),
        fine_regulation=bool(misc.get("fine_regulation")),
        add_del_num_allow=bool(misc.get("add_del_num_allow")),
        use_level_sensor=bool(misc.get("use_level_sensor")),
        use_at_neg_t_water=bool(misc.get("use_at_neg_t_water")),
        use_relay_overheat=bool(misc.get("use_relay_overheat")),
        low_water_warn_enabled=bool(data.water_warn_enable),
        low_water_warn=data.water_warn_low,
        tcorr_room=data.tcorr_air,
        tcorr_outdoor=data.tcorr_o_air,
        tcorr_limit=data.limits or 5,
        pump_timeout=data.pump_off_tout,
    )
    state.datetime = DateTime(
        year=data.datetime.year,
        month=data.datetime.month,
        day=data.datetime.day,
        hour=data.datetime.hour,
        minute=data.datetime.minute,
        second=data.datetime.second,
        week_day=data.week_day,
    )
    return state


class ZotaClient:
    """Poll/set client for one boiler."""

    def __init__(
        self,
        host: str,
        port: int = 1977,
        *,
        boiler_id: str = "",
        password: str = "",
    ) -> None:
        self._transport = ZotaTransport(host, port)
        self._boiler_id = boiler_id
        self._password = password
        self._authorized = False
        self._info = BoilerInfo(serial=boiler_id)

    @property
    def host(self) -> str:
        return self._transport.host

    @property
    def port(self) -> int:
        return self._transport.port

    async def connect(self) -> None:
        """Open the TCP connection and authorize when credentials are known."""
        await self._transport.connect()
        if self._boiler_id and self._password:
            await self._authorize()

    async def close(self) -> None:
        await self._transport.close()
        self._authorized = False

    async def _authorize(self) -> None:
        raw = await self._transport.request(
            proto.build_auth_request(int(self._boiler_id), int(self._password)),
            proto.split_frame,
        )
        frame = proto.Frame.parse(raw)
        if frame.link != proto.Link.AUTHORIZATION:
            raise ZotaProtocolError(f"ожидался AUTH_REPLY, получено link={frame.link}")
        reply = proto.parse_auth_reply(frame.payload)
        if reply.result != proto.AuthResult.AUTH_OK:
            raise ZotaAuthError(f"авторизация отклонена (result={reply.result})")
        self._authorized = True
        _LOGGER.debug("authorized as boiler id %s", self._boiler_id)

    async def _command(self, request: bytes, cmd: proto.Command) -> bytes:
        """Send one command frame and return the reply payload after req/rep codes."""
        raw = await self._transport.request(request, proto.split_frame)
        frame = proto.Frame.parse(raw)
        if frame.link != proto.Link.BOILER or frame.op != proto.ReqOp.REPLY:
            raise ZotaProtocolError(
                f"неожиданный ответ link={frame.link} op={frame.op} для {cmd.name}"
            )
        reply = proto.parse_command_reply(frame.payload)
        if reply.req_code != cmd:
            _LOGGER.warning(
                "reply for another command: expected %s got %s", cmd, reply.req_code
            )
        if reply.rep_code != proto.CmdResult.RES_OK:
            if reply.rep_code == proto.CmdResult.RES_ACCESS_DENIED:
                self._authorized = False
            raise ZotaProtocolError(
                f"{cmd.name}: отказано (rep_code={reply.rep_code})"
            )
        return reply.rest

    async def update(self) -> ZotaState:
        """Refresh boiler info (first poll) and data, return the state snapshot."""
        if not self._info.power_kw:
            try:
                rest = await self._command(proto.build_get(proto.Command.GET_BOILER_INFO), proto.Command.GET_BOILER_INFO)
                info = proto.BoilerInfo.parse(rest)
                self._info.model_code = info.model_code
                self._info.power_kw = info.power_kw
                self._info.firmware = info.firmware
            except ZotaConnectionError:
                raise
            except Exception as err:  # noqa: BLE001 — info is optional
                _LOGGER.debug("GET_BOILER_INFO failed: %s", err)

        rest = await self._command(
            proto.build_get(proto.Command.GET_BOILER_DATA),
            proto.Command.GET_BOILER_DATA,
        )
        data = proto.LuxData.parse(rest)
        state = _state_from_data(data, self._info)

        # расписание термостата (GET_TMSTAT) — дополняем снимок
        try:
            tm = await self.get_tmstate()
            state.thermostat = ThermostatSchedule(
                version=tm.version,
                mode=tm.mode,
                periods_workday=tm.periods_workday,
                t_air_workday=tm.t_air_workday,
                periods_holiday=tm.periods_holiday,
                t_air_holiday=tm.t_air_holiday,
                available=True,
            )
        except Exception as err:  # noqa: BLE001 — расписание не критично
            _LOGGER.debug("GET_TMSTAT failed: %s", err)
        return state

    async def get_tmstate(self) -> proto.TmState:
        rest = await self._command(
            proto.build_get(proto.Command.GET_TMSTAT), proto.Command.GET_TMSTAT
        )
        return proto.TmState.parse(rest)

    # --- setters ----------------------------------------------------------

    async def set_power(self, stages: int) -> None:
        """Задать мощность в ступенях (0..3)."""
        await self._command(proto.build_set_power(stages), proto.Command.SET_POWER)

    async def set_coolant_setpoint(self, temp: int) -> None:
        """Заданная t теплоносителя (30..90 °C)."""
        await self._command(proto.build_set_water(temp), proto.Command.SET_WATER)

    async def set_room_setpoint(self, temp: int) -> None:
        """Заданная t помещения (5..35 °C)."""
        await self._command(proto.build_set_air(temp), proto.Command.SET_AIR)

    async def set_pump_timeout(self, minutes: int) -> None:
        await self._command(
            proto.build_set_pump_tout(minutes), proto.Command.SET_PUMP_TOUT
        )

    async def set_low_water_warn(self, enable: bool, temp: int) -> None:
        await self._command(
            proto.build_set_low_t_water_warn(enable, temp),
            proto.Command.SET_LOW_TWAT_WARN,
        )

    async def set_weather_cfg(self, coeff: int, air_ust: int) -> None:
        await self._command(
            proto.build_set_weather_cfg(coeff, air_ust), proto.Command.SET_WEATHER_CFG
        )

    async def set_misc_cfg(self, flags: int) -> None:
        await self._command(proto.build_set_misc_cfg(flags), proto.Command.SET_MISC_CFG)

    async def set_tcorr(self, room: int, outdoor: int) -> None:
        await self._command(
            proto.build_set_tcorr(room, outdoor), proto.Command.SET_TCORR
        )

    async def set_datetime(
        self, year: int, month: int, day: int, hour: int, minute: int, second: int
    ) -> None:
        await self._command(
            proto.build_set_datetime(year, month, day, hour, minute, second),
            proto.Command.SET_DATE_TIME,
        )

    async def set_thermostat(self, tm: proto.TmState) -> None:
        """Записать термостат/расписание (структура LuxThermostat)."""
        await self._command(
            proto.build_set(proto.Command.SET_TMSTAT, tm.encode()),
            proto.Command.SET_TMSTAT,
        )
