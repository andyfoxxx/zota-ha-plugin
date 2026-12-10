"""Async TCP transport for the ZOTA LAN module (port 1977).

Protocol-agnostic: sends raw request bytes and reads raw response bytes.
Frame parsing lives in :mod:`protocol`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from .exceptions import ZotaConnectionError, ZotaTimeoutError

_LOGGER = logging.getLogger(__name__)

# Frame splitter signature: (buffer) -> (frame, rest) | (None, buffer)
FrameSplitter = Callable[[bytes], tuple[bytes, bytes] | None]


class ZotaTransport:
    """One-at-a-time request/response TCP channel to the module."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        connect_timeout: float = 5.0,
        io_timeout: float = 5.0,
    ) -> None:
        self._host = host
        self._port = port
        self._connect_timeout = connect_timeout
        self._io_timeout = io_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        if self.connected:
            return
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self._host, self._port),
                self._connect_timeout,
            )
        except asyncio.TimeoutError as err:
            raise ZotaTimeoutError(
                f"connect to {self._host}:{self._port} timed out"
            ) from err
        except OSError as err:
            raise ZotaConnectionError(
                f"cannot connect to {self._host}:{self._port}: {err}"
            ) from err
        _LOGGER.debug("connected to %s:%s", self._host, self._port)

    async def close(self) -> None:
        if self._writer is None:
            return
        try:
            self._writer.close()
            await self._writer.wait_closed()
        except (OSError, asyncio.CancelledError):  # noqa: PERF203
            pass
        finally:
            self._writer = None
            self._reader = None

    async def request(
        self,
        payload: bytes,
        splitter: FrameSplitter,
        *,
        max_response: int = 65536,
    ) -> bytes:
        """Send ``payload`` and return exactly one frame as cut by ``splitter``.

        Access is serialized: only one request is in flight at a time, which
        matches the request/response nature of the module protocol.
        """
        async with self._lock:
            await self.connect()
            assert self._writer is not None and self._reader is not None
            try:
                self._writer.write(payload)
                await asyncio.wait_for(self._writer.drain(), self._io_timeout)
            except asyncio.TimeoutError as err:
                await self.close()
                raise ZotaTimeoutError("write timed out") from err
            except OSError as err:
                await self.close()
                raise ZotaConnectionError(f"write failed: {err}") from err

            buf = b""
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self._io_timeout
            while True:
                parsed = splitter(buf)
                if parsed is not None:
                    frame, rest = parsed
                    if rest:
                        _LOGGER.debug("discarding %d trailing bytes", len(rest))
                    return frame
                if len(buf) > max_response:
                    await self.close()
                    raise ZotaConnectionError("response too large / unparseable")
                remaining = deadline - loop.time()
                if remaining <= 0:
                    await self.close()
                    raise ZotaTimeoutError("read timed out")
                try:
                    chunk = await asyncio.wait_for(
                        self._reader.read(4096), remaining
                    )
                except asyncio.TimeoutError as err:
                    await self.close()
                    raise ZotaTimeoutError("read timed out") from err
                except OSError as err:
                    await self.close()
                    raise ZotaConnectionError(f"read failed: {err}") from err
                if not chunk:
                    await self.close()
                    raise ZotaConnectionError("connection closed by module")
                buf += chunk

    async def __aenter__(self) -> "ZotaTransport":
        await self.connect()
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()


async def try_open(host: str, port: int, timeout: float = 3.0) -> bool:
    """Return True if a TCP connection to host:port can be established."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout
        )
    except (asyncio.TimeoutError, OSError):
        return False
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return True


async def run_with_retries(
    func: Callable[[], Awaitable[Any]],
    *,
    retries: int = 2,
    backoff: float = 1.5,
) -> Any:
    """Run ``func`` retrying transient connection errors."""
    attempt = 0
    while True:
        try:
            return await func()
        except ZotaConnectionError:
            attempt += 1
            if attempt > retries:
                raise
            await asyncio.sleep(backoff * attempt)
