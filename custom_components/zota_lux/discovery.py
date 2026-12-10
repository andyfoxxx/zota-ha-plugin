"""Network discovery of ZOTA LAN modules.

Signature of a module: it listens on TCP 1977 and answers GET_BOILER_INFO
(model code, nominal power, firmware) — a combination no other device has.

Used by the config flow to find the boiler automatically at setup.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import socket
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


def networks_from_supervisor(payload: dict) -> list[ipaddress.IPv4Network]:
    """Подсети из ответа Supervisor API /network/info."""
    nets: list[ipaddress.IPv4Network] = []
    for iface in payload.get("data", {}).get("interfaces", []):
        if not iface.get("enabled") or not iface.get("connected"):
            continue
        ipv4 = iface.get("ipv4") or {}
        for addr in ipv4.get("address") or []:
            try:
                net = ipaddress.ip_network(addr, strict=False)
            except ValueError:
                continue
            if isinstance(net, ipaddress.IPv4Network) and net.is_private:
                nets.append(net)
    return nets


def networks_from_local_ip() -> list[ipaddress.IPv4Network]:
    """Запасной вариант: подсеть по локальному IP процесса (предполагаем /24)."""
    try:
        ip = socket.gethostbyname(socket.gethostname())
        addr = ipaddress.ip_address(ip)
        if addr.is_private:
            return [ipaddress.ip_network(f"{ip}/24", strict=False)]
    except OSError:
        pass
    return []


async def async_candidate_networks(hass) -> list[ipaddress.IPv4Network]:  # noqa: ANN001
    """Подсети для сканирования: Supervisor (HAOS) -> локальный IP."""
    nets: list[ipaddress.IPv4Network] = []
    token = os.environ.get("SUPERVISOR_TOKEN")
    if token:
        try:
            session = __import__(
                "homeassistant.helpers.aiohttp_client", fromlist=["async_get_clientsession"]
            ).async_get_clientsession(hass)
            resp = await session.get(
                "http://supervisor/network/info",
                headers={"X-Supervisor-Token": token},
                timeout=5,
            )
            if resp.status == 200:
                nets = networks_from_supervisor(await resp.json())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Supervisor API недоступен, использую локальный IP")
    if not nets:
        nets = networks_from_local_ip()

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
        nets = networks_from_local_ip()

    found: list[FoundBoiler] = []
    for net in nets:
        _LOGGER.debug("Поиск ZOTA LAN в %s", net)
        hosts = await _scan_port(net)
        if not hosts:
            continue
        results = await asyncio.gather(*(_probe_boiler(h) for h in hosts))
        found.extend(r for r in results if r is not None)
    return found
