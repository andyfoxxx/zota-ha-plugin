"""Exceptions of the ZOTA Lux client library."""

from __future__ import annotations


class ZotaError(Exception):
    """Base error for the ZOTA Lux client."""


class ZotaConnectionError(ZotaError):
    """Transport-level failure (connect/read/write)."""


class ZotaTimeoutError(ZotaConnectionError):
    """The module did not answer in time."""


class ZotaProtocolError(ZotaError):
    """The module answered with an unexpected/invalid frame."""


class ZotaAuthError(ZotaError):
    """Authentication with the module or the cloud failed."""
