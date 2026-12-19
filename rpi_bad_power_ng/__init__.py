"""A library reading under-voltage status from the official Raspberry Pi kernel.

Minimal kernel needed is 4.14+.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import logging
import os
from pathlib import Path

from rpi_bad_power_ng._sysfs import is_readable_file, parse_alarm_value
from rpi_bad_power_ng.board import (
    BoardInfo,
    BootloaderInfo,
    PowerSupplyInfo,
    UsbPdPdo,
    decode_revision,
    get_board_info,
)
from rpi_bad_power_ng.exceptions import RpiBadPowerError
from rpi_bad_power_ng.hardware import (
    CpuFrequencyStatus,
    FanStatus,
    HardwareMetrics,
    NvmeThermalStatus,
    RtcBatteryStatus,
    ThermalTripPoint,
    find_hwmon_by_name,
    get_hardware_metrics,
)
from rpi_bad_power_ng.throttled import (
    ThrottledFlag,
    ThrottledStatus,
    read_throttled_status,
)
from rpi_bad_power_ng.vcio import (
    DEV_VCIO,
    PmicMetrics,
    PmicRail,
    get_pmic_metrics,
    get_vcio_throttled_status,
    parse_pmic_read_adc,
    run_vcio_gencmd,
)
from rpi_bad_power_ng.watcher import AsyncUnderVoltageWatcher, supports_sysfs_poll

__version__ = "0.5.0"

__all__ = [
    "DEV_VCIO",
    "HWMON_NAME",
    "SYSFILE_HWMON_DIR",
    "SYSFILE_HWMON_FILE",
    "SYSFILE_LEGACY",
    "UNDERVOLTAGE_STICKY_BIT",
    "AsyncUnderVoltageWatcher",
    "BoardInfo",
    "BootloaderInfo",
    "CpuFrequencyStatus",
    "FanStatus",
    "HardwareMetrics",
    "NvmeThermalStatus",
    "PmicMetrics",
    "PmicRail",
    "PowerSupplyInfo",
    "RpiBadPowerError",
    "RtcBatteryStatus",
    "ThermalTripPoint",
    "ThrottledFlag",
    "ThrottledStatus",
    "UnderVoltage",
    "UnderVoltageLegacy",
    "UnderVoltageNew",
    "UsbPdPdo",
    "__version__",
    "decode_revision",
    "find_hwmon_by_name",
    "get_board_info",
    "get_hardware_metrics",
    "get_pmic_metrics",
    "get_rpi_volt_hwmon",
    "get_throttled_status",
    "get_vcio_throttled_status",
    "new_under_voltage",
    "parse_pmic_read_adc",
    "run_vcio_gencmd",
]

_LOGGER = logging.getLogger("rpi_bad_power")

HWMON_NAME = "rpi_volt"

SYSFILE_HWMON_DIR = "/sys/class/hwmon"
SYSFILE_HWMON_FILE = "in0_lcrit_alarm"
SYSFILE_LEGACY = "/sys/devices/platform/soc/soc:firmware/get_throttled"

UNDERVOLTAGE_STICKY_BIT = 1 << 16


def get_rpi_volt_hwmon(
    hwmon_dir: str | os.PathLike[str] | None = None,
) -> str | None:
    """Find the ``rpi_volt`` hwmon device directory path."""
    target_dir = hwmon_dir if hwmon_dir is not None else SYSFILE_HWMON_DIR
    found = find_hwmon_by_name(HWMON_NAME, target_dir)
    return str(found) if found is not None else None


class UnderVoltage(ABC):
    """Abstract base class for reading Raspberry Pi under-voltage status."""

    @property
    def supports_push(self) -> bool:
        """Return True if kernel ``sysfs_notify`` push notifications are supported."""
        return False

    @abstractmethod
    def get(self) -> bool:
        """Get current under-voltage status."""

    def async_watch(self, *, emit_initial: bool = True) -> AsyncUnderVoltageWatcher:
        """Watch for kernel under-voltage events asynchronously."""
        raise NotImplementedError(
            f"{type(self).__name__} does not support push notifications"
        )


class UnderVoltageNew(UnderVoltage):
    """Read under-voltage status from the modern ``raspberrypi-hwmon`` sysfs entry."""

    def __init__(self, hwmon: str | os.PathLike[str]) -> None:
        """Initialize the modern hwmon under-voltage reader."""
        self._hwmon = os.fspath(hwmon)
        self._alarm_path = Path(self._hwmon) / SYSFILE_HWMON_FILE

    @property
    def alarm_path(self) -> Path:
        """Return the resolved ``in0_lcrit_alarm`` sysfs file path."""
        return self._alarm_path

    @property
    def supports_push(self) -> bool:
        """Return True if ``select.poll`` with ``POLLPRI`` is supported."""
        return supports_sysfs_poll()

    def async_watch(self, *, emit_initial: bool = True) -> AsyncUnderVoltageWatcher:
        """Return an async watcher for ``in0_lcrit_alarm`` kernel events."""
        if not self.supports_push:
            raise NotImplementedError(
                "sysfs_notify push watching requires select.poll with POLLPRI"
            )
        return AsyncUnderVoltageWatcher(
            self._alarm_path,
            emit_initial=emit_initial,
        )

    def get(self) -> bool:
        """Get under-voltage status from ``in0_lcrit_alarm``."""
        try:
            with self._alarm_path.open(encoding="utf-8") as file:
                raw = file.read()
        except OSError as err:
            raise RpiBadPowerError.from_os_error(
                "Failed to read under-voltage status",
                err,
                self._alarm_path,
            ) from err
        except UnicodeDecodeError as err:
            raise RpiBadPowerError(
                f"Failed to decode under-voltage status from {self._alarm_path}: {err}"
            ) from err
        return parse_alarm_value(raw, self._alarm_path)


class UnderVoltageLegacy(UnderVoltage):
    """Read under-voltage status from the legacy ``get_throttled`` sysfs entry."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        """Initialize the legacy under-voltage reader."""
        self._path: Path | None = Path(path) if path is not None else None

    @property
    def throttled_path(self) -> Path:
        """Return the ``get_throttled`` sysfs file path."""
        return self._path if self._path is not None else Path(SYSFILE_LEGACY)

    def get_throttled_status(self) -> ThrottledStatus:
        """Read and decode the full ``get_throttled`` firmware bitmask."""
        return read_throttled_status(self.throttled_path)

    def get(self) -> bool:
        """Get under-voltage status from ``get_throttled``."""
        status = self.get_throttled_status()
        return (status.raw & UNDERVOLTAGE_STICKY_BIT) == UNDERVOLTAGE_STICKY_BIT


def get_throttled_status(
    path: str | os.PathLike[str] | None = None,
    *,
    use_vcio_fallback: bool = True,
    vcio_device_path: str | os.PathLike[str] | None = None,
) -> ThrottledStatus | None:
    """Read and decode the Raspberry Pi ``get_throttled`` bitmask.

    Tries the legacy sysfs file first. When missing on modern kernels (e.g.
    Raspberry Pi 5 Linux 6.x), falls back to querying ``get_throttled`` via
    ``/dev/vcio`` when ``use_vcio_fallback=True`` and either no explicit
    ``path`` was provided or ``vcio_device_path`` was supplied explicitly.

    Returns ``None`` if neither interface is available on the current host.
    Raises :class:`RpiBadPowerError` if the sysfs file exists but cannot be
    read or contains invalid hexadecimal data.
    """
    target = Path(path) if path is not None else Path(SYSFILE_LEGACY)
    try:
        return read_throttled_status(target)
    except RpiBadPowerError as err:
        if isinstance(err.__cause__, (FileNotFoundError, NotADirectoryError)):
            if use_vcio_fallback and (path is None or vcio_device_path is not None):
                return get_vcio_throttled_status(device_path=vcio_device_path)
            return None
        raise


def new_under_voltage(
    *,
    hwmon_dir: str | os.PathLike[str] | None = None,
    legacy_path: str | os.PathLike[str] | None = None,
) -> UnderVoltage | None:
    """Create an ``UnderVoltage`` reader for the current Raspberry Pi kernel.

    Returns ``None`` on unsupported hardware, kernels, or container mounts.
    """
    hwmon = get_rpi_volt_hwmon(hwmon_dir)
    if hwmon is not None:
        candidate = UnderVoltageNew(hwmon)
        if is_readable_file(candidate.alarm_path):
            return candidate
        _LOGGER.debug(
            "Found %s hwmon at %s but %s is not readable",
            HWMON_NAME,
            hwmon,
            candidate.alarm_path,
        )

    target_legacy = (
        Path(legacy_path) if legacy_path is not None else Path(SYSFILE_LEGACY)
    )
    if is_readable_file(target_legacy):
        return UnderVoltageLegacy(legacy_path)

    return None
