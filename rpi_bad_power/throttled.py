"""Compatibility re-exports for :mod:`rpi_bad_power_ng.throttled`."""

from __future__ import annotations

from rpi_bad_power_ng.throttled import (
    ThrottledFlag,
    ThrottledStatus,
    read_throttled_status,
)

__all__ = ["ThrottledFlag", "ThrottledStatus", "read_throttled_status"]
