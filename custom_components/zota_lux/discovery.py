"""Network discovery of ZOTA LAN modules.

Signature of a module: it listens on TCP 1977 and answers GET_BOILER_INFO
(model code, nominal power, firmware) — a combination no other device has.

Used by the config flow to find the boiler automatically at setup.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from dataclasses import dataclass

try:  # в составе пакета интеграции
    from .api import protocol as proto
except ImportError:  # standalone (локальные тесты)
    from api import protocol as proto  # type: ignore[no-redef]

_LOGGER = logging.getLogger(__name__)

DISCOVERY_PORT = proto.DEFAULT_PORT if hasattr(proto, "DEFAULT_PORT") else 1977
SCAN_TIMEOUT = 0.4  # сек на TCP-пробу хоста
PROBE_TIMEOUT = 3.0  # сек на ответ GET_BOILER_INFO
CONCURRENCY = 250
MAX_HOSTS = 1024  # не сканируем подсети больше /22


@dataclass(slots=True)
class FoundBoiler:
    """Найденный модуль ZOTA LAN."""

    host: str
    model_code: int = 0
    power_kw: float = 0.0
    firmware: str = ""

    @property
    def label(self) -> str:
        parts = [self.host]
        if self.power_kw:
            parts.append(f"ZOTA {self.power_kw:g} кВт")
        if self.firmware:
            parts.append(f"ПО {self.firmware}")
        return " — ".join(parts)


def networks_from_adapters(adapters: list[dict]) -> list[ipaddress.IPv4Network]:
    """Приватные IPv4-подсети из данных сетевых адаптеров Home Assistant.

    Формат ``adapters`` — результат ``network.async_get_adapters()``.
    """
    nets: list[ipaddress.IPv4Network] = []
    for adapter in adapters:
        if not adapter.get("enabled") or not adapter.get("connected"):
            continue
        for ipv4 in adapter.get("ipv4") or []:
            addr = ipv4.get("address")
            if not addr:
                continue
            try:
                net = ipaddress.ip_network(
                    f"{addr}/{ipv4.get('network_prefix', 24)}", strict=False
                )
            except ValueError:
                continue
            if isinstance(net, ipaddress.IPv4Network) and net.is_private:
                nets.append(net)
    return nets


async def async_candidate_networks(hass) -> list[ipaddress.IPv4Network]:  # noqa: ANN001
    """Подсети для сканирования: адаптеры Home Assistant (без блокирующих вызовов)."""
    # Локальный импорт: модуль используется и вне HA (инструменты, тесты).
    from homeassistant.components import network

    nets = networks_from_adapters(await network.async_get_adapters(hass))

    # ограничиваем размер сканируемой подсети
    out: list[ipaddress.IPv4Network] = []
    for net in nets:
        if net.num_addresses > MAX_HOSTS * 4:
            continue
        out.append(net)
    return out


async def _scan_port(net: ipaddress.IPv4Network) -> list[str]:
    """Хосты подсети с открытым TCP 1977."""
    sem = asyncio.Semaphore(CONCURRENCY)
    open_hosts: list[str] = []

    async def probe(ip: str) -> None:
        async with sem:
            try:
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(ip, DISCOVERY_PORT), SCAN_TIMEOUT
                )
            except (asyncio.TimeoutError, OSError):
                return
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            open_hosts.append(ip)

    await asyncio.gather(*(probe(str(ip)) for ip in net.hosts()))
    return sorted(open_hosts, key=lambda s: tuple(int(p) for p in s.split(".")))


async def _probe_boiler(host: str) -> FoundBoiler | None:
    """Проверка: это точно модуль ZOTA (отвечает на GET_BOILER_INFO)."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, DISCOVERY_PORT), PROBE_TIMEOUT
        )
        writer.write(proto.build_get(proto.Command.GET_BOILER_INFO))
        await writer.drain()
        buf = b""
        deadline = asyncio.get_event_loop().time() + PROBE_TIMEOUT
        while asyncio.get_event_loop().time() < deadline:
            chunk = await asyncio.wait_for(
                reader.read(512), PROBE_TIMEOUT
            )
            if not chunk:
                break
            buf += chunk
            split = proto.split_frame(buf)
            if split is None:
                continue
            frame_raw, _ = split
            frame = proto.Frame.parse(frame_raw)
            writer.close()
            if frame.link == proto.Link.BOILER and frame.op == proto.ReqOp.REPLY:
                reply = proto.parse_command_reply(frame.payload)
                if reply.rep_code == proto.CmdResult.RES_OK:
                    info = proto.BoilerInfo.parse(reply.rest)
                    return FoundBoiler(
                        host=host,
                        model_code=info.model_code,
                        power_kw=info.power_kw,
                        firmware=info.firmware,
                    )
            return None
        writer.close()
    except (asyncio.TimeoutError, OSError, ValueError):
        return None
    return None


async def async_discover_boilers(hass, timeout: float = 15.0) -> list[FoundBoiler]:  # noqa: ANN001
    """Полный поиск: подсети -> скан 1977 -> проверка протоколом."""
    try:
        nets = await asyncio.wait_for(async_candidate_networks(hass), timeout)
    except asyncio.TimeoutError:
        # без сетей не сканируем: пользователь укажет IP вручную
        nets = []

    found: list[FoundBoiler] = []
    for net in nets:
        _LOGGER.debug("Поиск ZOTA LAN в %s", net)
        hosts = await _scan_port(net)
        if not hosts:
            continue
        results = await asyncio.gather(*(_probe_boiler(h) for h in hosts))
        found.extend(r for r in results if r is not None)
    return found
