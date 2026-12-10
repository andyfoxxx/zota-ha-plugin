"""Async client library for ZOTA Lux boilers behind the ZOTA LAN module."""

from .client import ZotaClient
from .exceptions import (
    ZotaAuthError,
    ZotaConnectionError,
    ZotaError,
    ZotaProtocolError,
    ZotaTimeoutError,
)
from .model import ZotaState

__all__ = [
    "ZotaAuthError",
    "ZotaClient",
    "ZotaConnectionError",
    "ZotaError",
    "ZotaProtocolError",
    "ZotaState",
    "ZotaTimeoutError",
]
