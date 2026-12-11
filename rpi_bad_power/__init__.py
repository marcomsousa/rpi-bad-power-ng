"""Backwards-compatible drop-in shim re-exporting :mod:`rpi_bad_power_ng`."""

from __future__ import annotations

from typing import TYPE_CHECKING

import rpi_bad_power_ng as _ng
from rpi_bad_power_ng import (
    HWMON_NAME,
    SYSFILE_HWMON_DIR,
    SYSFILE_HWMON_FILE,
    SYSFILE_LEGACY,
    UNDERVOLTAGE_STICKY_BIT,
    AsyncUnderVoltageWatcher,
    BoardInfo,
    CpuFrequencyStatus,
    FanStatus,
    HardwareMetrics,
    NvmeThermalStatus,
    RpiBadPowerError,
    ThrottledFlag,
    ThrottledStatus,
    UnderVoltage,
    UnderVoltageLegacy,
    UnderVoltageNew,
    __version__,
    decode_revision,
    get_board_info,
    get_hardware_metrics,
)

if TYPE_CHECKING:
    import os
    from pathlib import Path

__all__ = [
    "HWMON_NAME",
    "SYSFILE_HWMON_DIR",
    "SYSFILE_HWMON_FILE",
    "SYSFILE_LEGACY",
    "UNDERVOLTAGE_STICKY_BIT",
    "AsyncUnderVoltageWatcher",
    "BoardInfo",
    "CpuFrequencyStatus",
    "FanStatus",
    "HardwareMetrics",
    "NvmeThermalStatus",
    "RpiBadPowerError",
    "ThrottledFlag",
    "ThrottledStatus",
    "UnderVoltage",
    "UnderVoltageLegacy",
    "UnderVoltageNew",
    "__version__",
    "decode_revision",
    "find_hwmon_by_name",
    "get_board_info",
    "get_hardware_metrics",
    "get_rpi_volt_hwmon",
    "get_throttled_status",
    "new_under_voltage",
]


def find_hwmon_by_name(
    name: str,
    hwmon_dir: str | os.PathLike[str] | None = None,
) -> Path | None:
    """Return the first ``hwmon*`` directory whose ``name`` file matches ``name``."""
    target_dir = hwmon_dir if hwmon_dir is not None else SYSFILE_HWMON_DIR
    return _ng.find_hwmon_by_name(name, target_dir)


def get_rpi_volt_hwmon(
    hwmon_dir: str | os.PathLike[str] | None = None,
) -> str | None:
    """Find the ``rpi_volt`` hwmon device directory path."""
    target_dir = hwmon_dir if hwmon_dir is not None else SYSFILE_HWMON_DIR
    return _ng.get_rpi_volt_hwmon(target_dir)


def get_throttled_status(
    path: str | os.PathLike[str] | None = None,
) -> ThrottledStatus | None:
    """Read and decode the Raspberry Pi ``get_throttled`` sysfs bitmask."""
    target_path = path if path is not None else SYSFILE_LEGACY
    return _ng.get_throttled_status(target_path)


def new_under_voltage(
    *,
    hwmon_dir: str | os.PathLike[str] | None = None,
    legacy_path: str | os.PathLike[str] | None = None,
) -> UnderVoltage | None:
    """Create an ``UnderVoltage`` reader for the current Raspberry Pi kernel."""
    return _ng.new_under_voltage(
        hwmon_dir=hwmon_dir if hwmon_dir is not None else SYSFILE_HWMON_DIR,
        legacy_path=legacy_path if legacy_path is not None else SYSFILE_LEGACY,
    )
