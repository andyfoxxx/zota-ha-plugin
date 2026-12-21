"""Codec tests using real frames captured from a ZOTA Lux 9 boiler.

Frames were exchanged live with a ZOTA LAN module (192.168.88.28:1977):
    GET_BOILER_INFO / GET_BOILER_DATA / GET_TMSTAT / SET_WATER
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "zota_lux" / "api"))

import protocol as proto  # noqa: E402

# Реальные кадры (hex) с котла ZOTA Lux 9 кВт, ПО платы 0x0560
REPLY_INFO = bytes.fromhex("010001000900000000000012006005")
REPLY_DATA = bytes.fromhex(
    "010001002900010000000230001600f5ff0000000001033c1b3305"
    "0027030a0c1b05000b1a011201fb0502390000ff"
)
REPLY_TMSTAT = bytes.fromhex("010001000e000b00000001000910170618170618")
REPLY_SET_WATER_OK = bytes.fromhex("01000100040003000000")


def test_split_frame_handles_real_replies() -> None:
    for raw in (REPLY_INFO, REPLY_DATA, REPLY_TMSTAT, REPLY_SET_WATER_OK):
        split = proto.split_frame(raw)
        assert split is not None
        frame, rest = split
        assert frame == raw
        assert rest == b""


def test_split_frame_waits_for_full_frame() -> None:
    assert proto.split_frame(REPLY_DATA[:5]) is None
    frame, rest = proto.split_frame(REPLY_DATA + b"\x00")
    assert frame == REPLY_DATA
    assert rest == b"\x00"


def test_get_request_frames() -> None:
    # GET_BOILER_DATA: link=1 op=0 len=2 payload=cmd 1
    assert proto.build_get(proto.Command.GET_BOILER_DATA) == bytes.fromhex("0100000002000100")
    # GET_BOILER_INFO: payload=cmd 0
    assert proto.build_get(proto.Command.GET_BOILER_INFO) == bytes.fromhex("0100000002000000")
    # GET_TMSTAT: payload=cmd 11
    assert proto.build_get(proto.Command.GET_TMSTAT) == bytes.fromhex("0100000002000b00")


def test_set_water_request_matches_app() -> None:
    # SET_WATER 60: link=1 op=0 len=4 payload=cmd 3 + value 60
    assert proto.build_set_water(60) == bytes.fromhex("01000000040003003c00")


def test_set_limits_enforced() -> None:
    with pytest.raises(ValueError):
        proto.build_set_water(29)  # ниже WATER_MIN
    with pytest.raises(ValueError):
        proto.build_set_water(91)  # выше WATER_MAX
    with pytest.raises(ValueError):
        proto.build_set_power(4)  # больше POWER_MAX
    with pytest.raises(ValueError):
        proto.build_set_air(4)  # ниже AIR_MIN


def test_set_weather_cfg_sends_raw_bytes() -> None:
    # Незатронутое поле возвращается котлу ровно как есть,
    # включая 0xFF = «нет данных» (без подмены на 0 или 25).
    assert proto.build_set_weather_cfg(25, 255)[-2:] == bytes((25, 255))
    assert proto.build_set_weather_cfg(0, 26)[-2:] == bytes((0, 26))


def test_parse_info() -> None:
    frame = proto.Frame.parse(REPLY_INFO)
    assert frame.link == proto.Link.BOILER
    assert frame.op == proto.ReqOp.REPLY
    reply = proto.parse_command_reply(frame.payload)
    assert reply.req_code == proto.Command.GET_BOILER_INFO
    assert reply.rep_code == proto.CmdResult.RES_OK
    info = proto.BoilerInfo.parse(reply.rest)
    assert info.power_kw == 9.0  # Lux-9: 18 × 0.5 кВт
    assert info.version_main_board == 0x0560


def test_parse_data() -> None:
    frame = proto.Frame.parse(REPLY_DATA)
    reply = proto.parse_command_reply(frame.payload)
    assert reply.req_code == proto.Command.GET_BOILER_DATA
    assert reply.rep_code == proto.CmdResult.RES_OK
    data = proto.LuxData.parse(reply.rest)

    assert data.version == 2
    assert data.t_water == 48
    assert data.t_air == 22
    assert data.t_o_air == -11
    assert data.errors_raw == 0
    assert data.warnings_raw == 0
    assert data.power_cur == 1
    assert data.power_ust == 3
    assert data.water_ust == 60
    assert data.air_ust == 27
    assert data.weather_ust == 51
    assert data.week_day == 5
    assert (data.datetime.day, data.datetime.month, data.datetime.year) == (10, 12, 2027)
    assert data.weather_coeff == 11
    assert data.weather_air_ust == 26
    assert data.water_warn_enable == 1
    assert data.water_warn_low == 18
    assert (data.tcorr_air, data.tcorr_o_air) == (1, -5)

    # битовые поля: 1 ступень = ТЭН2 включён (+ насос)
    assert data.outputs == {
        "pump": True,
        "heater1": False,
        "heater2": True,
        "heater3": False,
        "crash_relay": False,
    }
    assert data.states == {"external_off": False, "weather_active": True}
    assert data.misc["use_on_delay"] is True
    assert data.misc["fine_regulation"] is False
    assert data.errors["overheat"] is False
    assert data.warnings["low_t_water"] is False


def test_parse_data_error_bits() -> None:
    # перегрев + обрыв предохранителя + критический перегрев
    data = proto.LuxData.parse(REPLY_DATA)
    data.errors_raw = 0x0023
    assert data.errors["overheat"] is True
    assert data.errors["fuse_break"] is True
    assert data.errors["critical_overheat"] is True
    assert data.errors["relay_overheat"] is False


def test_parse_tmstat() -> None:
    frame = proto.Frame.parse(REPLY_TMSTAT)
    reply = proto.parse_command_reply(frame.payload)
    assert reply.req_code == proto.Command.GET_TMSTAT
    tm = proto.TmState.parse(reply.rest)
    assert tm.version == 1
    assert tm.mode == 0  # NU
    assert tm.periods_workday == [(9, 16), (23, 6)]
    assert tm.t_air_workday == 24
    assert tm.periods_holiday == [(23, 6)]
    assert tm.t_air_holiday == 24
    # round-trip
    assert proto.TmState.parse(tm.encode()) == tm


def test_set_water_reply() -> None:
    frame = proto.Frame.parse(REPLY_SET_WATER_OK)
    reply = proto.parse_command_reply(frame.payload)
    assert reply.req_code == proto.Command.SET_WATER
    assert reply.rep_code == proto.CmdResult.RES_OK


def test_auth_request_layout() -> None:
    raw = proto.build_auth_request(123456, 654321)
    frame = proto.Frame.parse(raw)
    assert frame.link == proto.Link.AUTHORIZATION
    assert frame.op == proto.ReqOp.REQUEST
    assert len(frame.payload) == 12
    auth_type, dev_type, serial, password = __import__("struct").unpack("<HHII", frame.payload)
    assert auth_type == 0  # AUTH_WITH_NUM
    assert dev_type == proto.ClientApp.DESKTOP
    assert serial == 123456
    assert password == 654321


def test_power_scaling_for_different_boilers() -> None:
    """Номинал приходит в единицах 0.5 кВт и пересчитывается верно:
    9 кВт (raw 18) -> ступень 3 кВт; 12 кВт (raw 24) -> ступень 4 кВт."""
    info9 = proto.BoilerInfo.parse(bytes.fromhex("0012006005"))
    assert info9.power_kw == 9.0
    assert round(info9.power_kw / 3, 1) == 3.0

    info12 = proto.BoilerInfo.parse(bytes.fromhex("0018006005"))
    assert info12.power_kw == 12.0
    assert round(info12.power_kw / 3, 1) == 4.0

    # мощность в кВт для заданных ступеней
    step = round(info12.power_kw / 3, 1)
    assert [round(s * step, 1) for s in range(4)] == [0.0, 4.0, 8.0, 12.0]
