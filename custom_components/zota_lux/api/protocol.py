"""Wire codec for the ZOTA LAN module protocol (ZOTA Lux family).

Recovered from the ZOTA Net app (ru.vashkpi.zota v2.11.4). See docs/PROTOCOL.md.

Frame layout (all multi-byte ints are little-endian u16 unless noted):

    offset 0  u16 link_type   (LINK: FRM_AUTHORIZATION=0, FRM_BOILER=1, FRM_SERVER=2)
    offset 2  u16 request_op  (REQUEST: FRM_REQUEST=0, FRM_REPLY=1, FRM_COMMAND=2,
                              FRM_NOTIFICATION=3, FRM_NOP=4)
    offset 4  u16 length      payload length in bytes
    offset 6  payload         `length` bytes

A command frame payload starts with the command code (u16), a reply frame
payload starts with ``req_code`` (u16) + ``rep_code`` (u16).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from enum import IntEnum

# --- header ---------------------------------------------------------------
HEADER_SIZE = 6


class Link(IntEnum):
    """``PROTOCOL_DEFINE$LINK_FRAME_TYPE`` — header field ``link_type``."""

    AUTHORIZATION = 0
    BOILER = 1
    SERVER = 2


class ReqOp(IntEnum):
    """``PROTOCOL_DEFINE$REQUEST_TYPE`` — header field ``request_op``."""

    REQUEST = 0
    REPLY = 1
    COMMAND = 2
    NOTIFICATION = 3
    NOP = 4


class Command(IntEnum):
    """``PROTOCOL_DEFINE$LUX_CMD_TYPE`` — command codes."""

    GET_BOILER_INFO = 0
    GET_BOILER_DATA = 1
    SET_AIR = 2
    SET_WATER = 3
    SET_POWER = 4
    SET_MISC_CFG = 5
    SET_DATE_TIME = 6
    SET_WEATHER_CFG = 7
    SET_PUMP_TOUT = 8
    SET_TCORR = 9
    SET_LOW_TWAT_WARN = 10
    GET_TMSTAT = 11
    SET_TMSTAT = 12
    SEND_TOKEN = 100
    REG_LISTEN = 101
    UNREG_LISTEN = 102


class CmdResult(IntEnum):
    """``PROTOCOL_DEFINE$CMD_RESPONSE`` — reply codes."""

    RES_OK = 0
    RES_INVALID_ARG = 1
    RES_UNSUP_CMD = 2
    RES_ACCESS_DENIED = 3
    RES_FAILED = 4
    RES_SENSLESS_CMD = 5
    RES_TIMEOUT = 100
    RES_SOCKET_CLOSED = 101


class AuthResult(IntEnum):
    """``PROTOCOL_DEFINE$AUTH_RESPONSE``."""

    AUTH_OK = 0
    AUTH_FAILED = 1


class ClientApp(IntEnum):
    """``PROTOCOL_DEFINE$CLIENT_APP`` — value of AUTH_REQUEST.DevType."""

    ANDROID = 0
    IOS = 1
    WINDOWS = 2
    DESKTOP = 3
    WEB = 4


AUTH_WITH_NUM = 0  # ``PROTOCOL_DEFINE$AUTH_TYPE``

# --- Lux parameter limits (``frames.Define$TempDef`` / ``Define$TimeDef``) ---
AIR_MIN, AIR_MAX = 5, 35  # заданная t помещения, °C
WATER_MIN, WATER_MAX = 30, 90  # заданная t теплоносителя, °C
POWER_MIN, POWER_MAX = 0, 3  # мощность (ступени)
PUMP_TOUT_MIN, PUMP_TOUT_MAX = 0, 60  # таймаут насоса, мин
LOW_WATER_WARN_MIN, LOW_WATER_WARN_MAX = 0, 90  # порог низкой t, °C
WEATHER_COEFF_MIN, WEATHER_COEFF_MAX = 0, 60
WEATHER_OAIR_MIN, WEATHER_OAIR_MAX = 5, 35

# --- bit layouts ----------------------------------------------------------
ERROR_BITS = {
    0x0001: "overheat",  # Перегрев теплоносителя
    0x0002: "fuse_break",  # Обрыв предохранителя
    0x0004: "water_sensor",  # Неисправность датчика воды
    0x0008: "level_sensor",  # Низкий уровень воды
    0x0010: "relay_overheat",  # Перегрев реле
    0x0020: "critical_overheat",  # Критический перегрев
}
WARNING_BITS = {
    0x0001: "low_t_water",  # Низкая температура воды
    0x0002: "o_air_sensor",  # Неисправность датчика уличной температуры
}
OUTPUT_BITS = {
    0x01: "pump",
    0x02: "heater1",
    0x04: "heater2",
    0x08: "heater3",
    0x10: "crash_relay",
}
STATE_BITS = {
    0x01: "external_off",
    0x02: "weather_active",
}
MISC_BITS = {
    0x01: "use_on_delay",
    0x02: "fine_regulation",  # SOFT
    0x04: "add_del_num_allow",
    0x08: "use_level_sensor",
    0x10: "use_at_neg_t_water",
    0x20: "use_relay_overheat",
}


def _bits(value: int, table: dict[int, str]) -> dict[str, bool]:
    return {name: bool(value & mask) for mask, name in table.items()}


# --- primitives -----------------------------------------------------------


def u16le(value: int) -> bytes:
    return struct.pack("<H", value & 0xFFFF)


def i16le(value: int) -> bytes:
    return struct.pack("<h", value)


def u32le(value: int) -> bytes:
    return struct.pack("<I", value & 0xFFFFFFFF)


def build_header(link: Link, op: ReqOp, length: int) -> bytes:
    return u16le(link) + u16le(op) + u16le(length)


def split_frame(buf: bytes) -> tuple[bytes, bytes] | None:
    """Return (frame, rest) if ``buf`` starts with a complete frame."""
    if len(buf) < HEADER_SIZE:
        return None
    length = struct.unpack_from("<H", buf, 4)[0]
    total = HEADER_SIZE + length
    if len(buf) < total:
        return None
    return buf[:total], buf[total:]


@dataclass(slots=True)
class Frame:
    link: int
    op: int
    payload: bytes

    @classmethod
    def parse(cls, raw: bytes) -> "Frame":
        link, op, length = struct.unpack_from("<HHH", raw, 0)
        return cls(link, op, raw[HEADER_SIZE : HEADER_SIZE + length])


# --- requests -------------------------------------------------------------


def build_auth_request(serial: int, password: int, dev_type: int = ClientApp.DESKTOP) -> bytes:
    """AUTH_REQUEST: AuthType u16, DevType u16, Serial u32, Password u32."""
    payload = u16le(AUTH_WITH_NUM) + u16le(dev_type) + u32le(serial) + u32le(password)
    return build_header(Link.AUTHORIZATION, ReqOp.REQUEST, len(payload)) + payload


def build_get(cmd: Command) -> bytes:
    """Read-only command request (GET_BOILER_INFO / GET_BOILER_DATA / GET_TMSTAT)."""
    payload = u16le(cmd)
    return build_header(Link.BOILER, ReqOp.REQUEST, len(payload)) + payload


def build_set(cmd: Command, params: bytes) -> bytes:
    """SET_* command request: cmd u16 + parameter bytes."""
    payload = u16le(cmd) + params
    return build_header(Link.BOILER, ReqOp.REQUEST, len(payload)) + payload


def build_set_power(stages: int) -> bytes:
    if not POWER_MIN <= stages <= POWER_MAX:
        raise ValueError(f"power stages must be {POWER_MIN}..{POWER_MAX}")
    return build_set(Command.SET_POWER, u16le(stages))


def build_set_water(temp: int) -> bytes:
    if not WATER_MIN <= temp <= WATER_MAX:
        raise ValueError(f"coolant setpoint must be {WATER_MIN}..{WATER_MAX}")
    return build_set(Command.SET_WATER, u16le(temp))


def build_set_air(temp: int) -> bytes:
    if not AIR_MIN <= temp <= AIR_MAX:
        raise ValueError(f"room setpoint must be {AIR_MIN}..{AIR_MAX}")
    return build_set(Command.SET_AIR, u16le(temp))


def build_set_pump_tout(minutes: int) -> bytes:
    if not PUMP_TOUT_MIN <= minutes <= PUMP_TOUT_MAX:
        raise ValueError(f"pump timeout must be {PUMP_TOUT_MIN}..{PUMP_TOUT_MAX}")
    return build_set(Command.SET_PUMP_TOUT, u16le(minutes))


def build_set_low_t_water_warn(enable: bool, temp: int) -> bytes:
    return build_set(Command.SET_LOW_TWAT_WARN, bytes((1 if enable else 0, temp & 0xFF)))


def build_set_weather_cfg(coeff: int, air_ust: int) -> bytes:
    return build_set(Command.SET_WEATHER_CFG, bytes((coeff & 0xFF, air_ust & 0xFF)))


def build_set_misc_cfg(flags: int) -> bytes:
    return build_set(Command.SET_MISC_CFG, bytes((flags & 0xFF,)))


def build_set_tcorr(air: int, o_air: int) -> bytes:
    """Temperature corrections for room/outdoor sensors, i8 each."""
    return build_set(Command.SET_TCORR, struct.pack("<bb", air, o_air))


def build_set_datetime(
    year: int, month: int, day: int, hour: int, minute: int, second: int
) -> bytes:
    """Boiler clock: sec, min, hour, day, month, year-2000, one byte each."""
    return build_set(
        Command.SET_DATE_TIME,
        bytes((second, minute, hour, day, month, year - 2000)),
    )


# --- replies --------------------------------------------------------------


@dataclass(slots=True)
class CommandReply:
    req_code: int
    rep_code: int
    rest: bytes


def parse_command_reply(payload: bytes) -> CommandReply:
    req_code, rep_code = struct.unpack_from("<HH", payload, 0)
    return CommandReply(req_code, rep_code, payload[4:])


@dataclass(slots=True)
class AuthReply:
    auth_type: int
    result: int


def parse_auth_reply(payload: bytes) -> AuthReply:
    auth_type, result = struct.unpack_from("<HH", payload, 0)
    return AuthReply(auth_type, result)


@dataclass(slots=True)
class Datetime:
    second: int = 0
    minute: int = 0
    hour: int = 0
    day: int = 0
    month: int = 0
    year: int = 2000  # хранится как year-2000

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> tuple["Datetime", int]:
        sec, minute, hour, day, month, year = struct.unpack_from("<6B", data, offset)
        return cls(sec, minute, hour, day, month, 2000 + year), offset + 6

    def encode(self) -> bytes:
        return bytes(
            (
                self.second,
                self.minute,
                self.hour,
                self.day,
                self.month,
                self.year - 2000,
            )
        )


@dataclass(slots=True)
class BoilerInfo:
    """GET_BOILER_INFO payload: Lux шлёт 5 байт (model, power, v_main),
    некоторые семейства — 7 байт (+ v_power_board)."""

    model_code: int = 0
    power_kw10: int = 0  # номинальная мощность в 0.5 кВт (см. LuxPowerCalculator)
    version_main_board: int = 0
    version_power_board: int = 0

    @classmethod
    def parse(cls, data: bytes) -> "BoilerInfo":
        if len(data) >= 7:
            model, power, vmain, vpower = struct.unpack_from("<BHHH", data, 0)
            return cls(model, power, vmain, vpower)
        if len(data) >= 5:
            model, power, vmain = struct.unpack_from("<BHH", data, 0)
            return cls(model, power, vmain, 0)
        raise ValueError(f"GET_BOILER_INFO payload too short: {len(data)} bytes")

    @property
    def power_kw(self) -> float:
        # LuxPowerCalculator: getNominalPowerX10() = powerFromFrame * 10 / 2
        return self.power_kw10 / 2.0

    @property
    def firmware(self) -> str:
        return f"{self.version_main_board:#06x}"


@dataclass(slots=True)
class LuxData:
    """GET_BOILER_DATA payload — структура ``frames.Data`` (Lux)."""

    version: int = 0
    t_water: int = 0  # теплоноситель, °C
    t_air: int = 0  # помещение, °C
    t_o_air: int = 0  # улица, °C
    errors_raw: int = 0
    warnings_raw: int = 0
    power_cur: int = 0  # активных ступеней
    power_ust: int = 0  # задано ступеней
    water_ust: int = 0  # заданная t теплоносителя, °C
    air_ust: int = 0  # заданная t помещения, °C
    weather_ust: int = 0  # заданная t по погодозависимому, °C
    week_day: int = 0
    datetime: Datetime = field(default_factory=Datetime)
    limits: int = 0  # граница коррекции tCorr
    pump_off_tout: int = 0  # таймаут насоса, мин
    weather_coeff: int = 0
    weather_air_ust: int = 0
    water_warn_enable: int = 0  # порог низкой t теплоносителя включён
    water_warn_low: int = 0  # порог низкой t теплоносителя, °C
    tcorr_air: int = 0  # коррекция датчика воздуха
    tcorr_o_air: int = 0  # коррекция датчика улицы
    outputs_raw: int = 0
    states_raw: int = 0
    misc_raw: int = 0
    thermostat_mode: int = 0
    thermostat_active: int = 0
    thermostat_air: int = 0  # заданная t по термостату

    @classmethod
    def parse(cls, data: bytes) -> "LuxData":
        if len(data) < 37:
            raise ValueError(f"GET_BOILER_DATA payload too short: {len(data)} bytes")
        out = cls()
        (
            out.version,
            out.t_water,
            out.t_air,
            out.t_o_air,
            out.errors_raw,
            out.warnings_raw,
            out.power_cur,
            out.power_ust,
            out.water_ust,
            out.air_ust,
            out.weather_ust,
            out.week_day,
        ) = struct.unpack_from("<BhhhHH6B", data, 0)
        off = 17
        out.datetime, off = Datetime.parse(data, off)
        out.limits = data[off]
        out.pump_off_tout = data[off + 1]
        out.weather_coeff = data[off + 2]
        out.weather_air_ust = data[off + 3]
        out.water_warn_enable = data[off + 4]
        out.water_warn_low = data[off + 5]
        out.tcorr_air, out.tcorr_o_air = struct.unpack_from("<bb", data, off + 6)
        out.outputs_raw = data[off + 8]
        out.states_raw = data[off + 9]
        out.misc_raw = data[off + 10]
        out.thermostat_mode = data[off + 11]
        out.thermostat_active = data[off + 12]
        out.thermostat_air = data[off + 13]
        return out

    # convenience bit views
    @property
    def errors(self) -> dict[str, bool]:
        return _bits(self.errors_raw, ERROR_BITS)

    @property
    def warnings(self) -> dict[str, bool]:
        return _bits(self.warnings_raw, WARNING_BITS)

    @property
    def outputs(self) -> dict[str, bool]:
        return _bits(self.outputs_raw, OUTPUT_BITS)

    @property
    def states(self) -> dict[str, bool]:
        return _bits(self.states_raw, STATE_BITS)

    @property
    def misc(self) -> dict[str, bool]:
        return _bits(self.misc_raw, MISC_BITS)


@dataclass(slots=True)
class TmState:
    """GET_TMSTAT payload — структура ``frames.LuxThermostat``.

    Структура (10 байт для ПО v2):
      u8 version, u8 mode (Define$ThermostatMode),
      программа 1: 2 периода × (u8 begin, u8 end) + u8 tAir,   # рабочий день
      программа 2: 1 период  × (u8 begin, u8 end) + u8 tAir    # выходной
    Времена — в часах (0..23), tAir — °C.
    """

    version: int = 0
    mode: int = 0  # NU=0, WORKDAY=1, HOLIDAY=2, WEEK=3, TOTAL=4
    periods_workday: list[tuple[int, int]] = field(default_factory=list)
    t_air_workday: int = 30
    periods_holiday: list[tuple[int, int]] = field(default_factory=list)
    t_air_holiday: int = 30

    PROGRAM_PERIODS = (2, 1)  # число периодов в каждой программе

    @classmethod
    def parse(cls, data: bytes) -> "TmState":
        out = cls(version=data[0], mode=data[1])
        off = 2
        for idx, count in enumerate(cls.PROGRAM_PERIODS):
            periods = []
            for _ in range(count):
                periods.append((data[off], data[off + 1]))
                off += 2
            t_air = data[off]
            off += 1
            if idx == 0:
                out.periods_workday, out.t_air_workday = periods, t_air
            else:
                out.periods_holiday, out.t_air_holiday = periods, t_air
        return out

    def encode(self) -> bytes:
        out = bytes((self.version & 0xFF, self.mode & 0xFF))
        for idx, count in enumerate(self.PROGRAM_PERIODS):
            periods = self.periods_workday if idx == 0 else self.periods_holiday
            t_air = self.t_air_workday if idx == 0 else self.t_air_holiday
            if len(periods) != count:
                raise ValueError(f"программа {idx}: нужно {count} периодов")
            for begin, end in periods:
                out += bytes((begin & 0xFF, end & 0xFF))
            out += bytes((t_air & 0xFF,))
        return out


@dataclass(slots=True)
class Notification:
    """NOTIFICATION payload — структура ``frames.Notify``."""

    notify_type: int = 0
    errors_raw: int = 0
    warnings_raw: int = 0
    time: Datetime = field(default_factory=Datetime)

    @classmethod
    def parse(cls, data: bytes) -> "Notification":
        notify_type, errors, warnings = struct.unpack_from("<HHH", data, 0)
        time, _ = Datetime.parse(data, 6)
        return cls(notify_type, errors, warnings, time)

    @property
    def errors(self) -> dict[str, bool]:
        return _bits(self.errors_raw, ERROR_BITS)

    @property
    def warnings(self) -> dict[str, bool]:
        return _bits(self.warnings_raw, WARNING_BITS)
