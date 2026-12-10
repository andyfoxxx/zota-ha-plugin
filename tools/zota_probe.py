"""Live probe for a ZOTA Lux boiler behind the ZOTA LAN module.

Examples:
    python tools/zota_probe.py --host 192.168.88.28 --serial 123456 --password 654321 --cmd data
    python tools/zota_probe.py --host 192.168.88.28 --serial 123456 --password 654321 --cmd watch
    python tools/zota_probe.py --host 192.168.88.28 --serial 123456 --password 654321 --cmd set-water 65

Commands: info | data | tmstat | watch | set-water N | set-air N | set-power N
Without --serial/--password the probe still sends GET requests (useful to
validate framing: a denied request answers with rep_code=3).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import sys
import time
from pathlib import Path

# Загружаем protocol.py напрямую, минуя пакет custom_components (он тянет HA).
_PROTO_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "zota_lux"
    / "api"
    / "protocol.py"
)
_spec = importlib.util.spec_from_file_location("zota_protocol", _PROTO_PATH)
proto = importlib.util.module_from_spec(_spec)
sys.modules["zota_protocol"] = proto
_spec.loader.exec_module(proto)  # type: ignore[union-attr]


def fmt_data(d: proto.LuxData) -> str:
    lines = [
        f"версия данных:      {d.version}",
        f"t теплоносителя:    {d.t_water} °C (задано {d.water_ust} °C)",
        f"t помещения:        {d.t_air} °C (задано {d.air_ust} °C)",
        f"t улицы:            {d.t_o_air} °C",
        f"мощность:           {d.power_cur}/{d.power_ust} ступени",
        f"термостат:          режим={d.thermostat_mode} активен={d.thermostat_active} t={d.thermostat_air} °C",
        f"погода:             coeff={d.weather_coeff} t={d.weather_ust}°C t_уст={d.weather_air_ust}°C",
        f"дата/время:         {d.datetime.day:02d}.{d.datetime.month:02d}.{d.datetime.year} "
        f"{d.datetime.hour:02d}:{d.datetime.minute:02d}:{d.datetime.second:02d} (дн.нед {d.week_day})",
        f"насос:              таймаут={d.pump_off_tout} мин",
        f"коррекции t:        воздух={d.tcorr_air} улица={d.tcorr_o_air} (граница {d.limits})",
        f"порог низкой t:     {d.water_warn_low} °C (вкл={d.water_warn_enable})",
        f"выходы:             {d.outputs}",
        f"состояния:          {d.states}",
        f"настройки:          {d.misc}",
        f"ошибки:             {d.errors}",
        f"предупреждения:     {d.warnings}",
    ]
    return "\n".join(lines)


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="192.168.88.28")
    ap.add_argument("--port", type=int, default=1977)
    ap.add_argument("--serial", type=int, default=None, help="ID котла (меню «Информация»)")
    ap.add_argument("--password", type=int, default=None, help="сетевой пароль")
    ap.add_argument("--cmd", default="data")
    ap.add_argument("--value", type=int, default=None)
    ap.add_argument("--watch", type=int, default=5, help="количество циклов для cmd=watch")
    args = ap.parse_args()

    reader, writer = await asyncio.open_connection(args.host, args.port)
    print(f"connected to {args.host}:{args.port}")

    async def request(raw: bytes, timeout: float = 5.0) -> proto.Frame:
        writer.write(raw)
        await writer.drain()
        buf = b""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = await asyncio.wait_for(reader.read(4096), deadline - time.monotonic())
            if not chunk:
                break
            buf += chunk
            while buf:
                split = proto.split_frame(buf)
                if split is None:
                    break
                frame_raw, buf = split
                frame = proto.Frame.parse(frame_raw)
                print(
                    f"<- link={frame.link} op={frame.op} len={len(frame.payload)} "
                    f"hex={frame_raw.hex()}"
                )
                if frame.op in (proto.ReqOp.NOP,):
                    continue
                return frame
        raise TimeoutError("нет ответа от модуля")

    # 1. Авторизация (если есть доступ)
    if args.serial is not None and args.password is not None:
        print("-> AUTH_REQUEST")
        frame = await request(proto.build_auth_request(args.serial, args.password))
        if frame.link == proto.Link.AUTHORIZATION:
            auth = proto.parse_auth_reply(frame.payload)
            print(f"   AUTH_REPLY: type={auth.auth_type} result={auth.result}")
            if auth.result != proto.AuthResult.AUTH_OK:
                print("   авторизация отклонена — проверьте ID и пароль")
                return 2
        else:
            print(f"   неожиданный кадр: link={frame.link} op={frame.op}")

    async def do_get(cmd: proto.Command) -> proto.Frame:
        print(f"-> {cmd.name}")
        return await request(proto.build_get(cmd))

    if args.cmd in ("info", "all"):
        frame = await do_get(proto.Command.GET_BOILER_INFO)
        reply = proto.parse_command_reply(frame.payload)
        print(f"   req={reply.req_code} rep={reply.rep_code}")
        if reply.rep_code == proto.CmdResult.RES_OK:
            info = proto.BoilerInfo.parse(reply.rest)
            print(
                f"   модель={info.model_code} мощность={info.power_kw} кВт "
                f"ПО основной платы={info.version_main_board:#06x} "
                f"силовой={info.version_power_board:#06x}"
            )

    if args.cmd in ("data", "all", "watch"):
        cycles = args.watch if args.cmd == "watch" else 1
        for i in range(cycles):
            frame = await do_get(proto.Command.GET_BOILER_DATA)
            reply = proto.parse_command_reply(frame.payload)
            print(f"   req={reply.req_code} rep={reply.rep_code}")
            if reply.rep_code == proto.CmdResult.RES_OK:
                data = proto.LuxData.parse(reply.rest)
                print(fmt_data(data))
            if i + 1 < cycles:
                await asyncio.sleep(3)

    if args.cmd == "tmstat":
        frame = await do_get(proto.Command.GET_TMSTAT)
        reply = proto.parse_command_reply(frame.payload)
        print(f"   req={reply.req_code} rep={reply.rep_code}")
        if reply.rep_code == proto.CmdResult.RES_OK:
            tm = proto.TmState.parse(reply.rest)
            print(f"   версия={tm.version} режим={tm.mode}")
            print(f"   рабочий день: t={tm.t_air_workday} °C интервалы={tm.periods_workday}")
            print(f"   выходной:     t={tm.t_air_holiday} °C интервалы={tm.periods_holiday}")

    setters = {
        "set-water": lambda v: proto.build_set_water(v),
        "set-air": lambda v: proto.build_set_air(v),
        "set-power": lambda v: proto.build_set_power(v),
    }
    if args.cmd in setters:
        if args.value is None:
            print("нужно --value")
            return 2
        raw = setters[args.cmd](args.value)
        print(f"-> {args.cmd} {args.value}")
        frame = await request(raw)
        reply = proto.parse_command_reply(frame.payload)
        print(f"   req={reply.req_code} rep={reply.rep_code} "
              f"({'OK' if reply.rep_code == proto.CmdResult.RES_OK else 'ОТКАЗ'})")

    writer.close()
    await writer.wait_closed()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
