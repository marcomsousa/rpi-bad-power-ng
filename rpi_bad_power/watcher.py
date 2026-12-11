"""Compatibility re-exports for :mod:`rpi_bad_power_ng.watcher`."""

from __future__ import annotations

from rpi_bad_power_ng.watcher import (
    AsyncUnderVoltageWatcher,
    _read_alarm_fd,
    supports_sysfs_poll,
)

__all__ = ["AsyncUnderVoltageWatcher", "_read_alarm_fd", "supports_sysfs_poll"]
