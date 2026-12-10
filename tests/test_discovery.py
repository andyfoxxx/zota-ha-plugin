"""Tests for ZOTA LAN module discovery."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "zota_lux")
)

from discovery import (  # noqa: E402
    FoundBoiler,
    _probe_boiler,
    _scan_port,
    networks_from_supervisor,
)
from pid import PidParams  # noqa: E402, F401  (проверка, что пакет грузится)

SUPERVISOR_SAMPLE = {
    "result": "ok",
    "data": {
        "interfaces": [
            {
                "interface": "enp1s0",
                "enabled": True,
                "connected": True,
                "ipv4": {
                    "address": ["192.168.88.52/24"],
                    "gateway": "192.168.88.1",
                },
            },
            {
                "interface": "wlan0",
                "enabled": False,
                "connected": False,
                "ipv4": {"address": ["10.0.0.5/24"]},
            },
            {
                "interface": "docker0",
                "enabled": True,
                "connected": True,
                "ipv4": {"address": ["172.17.0.1/16"]},
            },
        ]
    },
}


def test_networks_from_supervisor_skips_disabled() -> None:
    nets = networks_from_supervisor(SUPERVISOR_SAMPLE)
    as_str = [str(n) for n in nets]
    assert "192.168.88.0/24" in as_str  # рабочий интерфейс
    assert not any(n.startswith("10.0.0") for n in as_str)  # выключенный wlan пропущен
    assert all(n.is_private for n in nets)


def test_found_boiler_label() -> None:
    b = FoundBoiler(host="192.168.88.28", power_kw=9.0, firmware="0x0560")
    assert b.label == "192.168.88.28 — ZOTA 9 кВт — ПО 0x0560"
    empty = FoundBoiler(host="192.168.88.29")
    assert empty.label == "192.168.88.29"


def test_scan_finds_open_port_and_probe_identifies_boiler() -> None:
    """Мини-TCP-сервер имитирует модуль: открытый 1977 + ответ GET_BOILER_INFO."""

    async def run() -> None:
        import struct

        async def handle(reader, writer):  # noqa: ANN001
            data = await reader.read(64)
            # любой запрос — отвечаем валидным GET_BOILER_INFO (9 байт данных)
            payload = struct.pack("<HH", 0, 0) + bytes.fromhex("0012006005")
            frame = bytes.fromhex("01000100") + struct.pack("<H", len(payload)) + payload
            writer.write(frame)
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 1977)
        try:
            # сканируем мини-подсеть 127.0.0.0/30 (только 127.0.0.1-2)
            import ipaddress

            hosts = await _scan_port(ipaddress.ip_network("127.0.0.0/30"))
            assert "127.0.0.1" in hosts
            # _probe_boiler ходит на 1977 — подменить порт нельзя, но ответ
            # сервера валиден и probe его распознает
            found = await _probe_boiler("127.0.0.1")
            assert found is not None
            assert found.power_kw == 9.0
            assert "9" in found.label
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())
