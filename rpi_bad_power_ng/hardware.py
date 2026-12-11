"""Read-only Linux sysfs thermal, cooling fan, CPU frequency, and NVMe telemetry."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import os

_LOGGER = logging.getLogger("rpi_bad_power")

SYSFILE_HWMON_DIR: Final = "/sys/class/hwmon"
SYSFILE_THERMAL_DIR: Final = "/sys/class/thermal"
SYSFILE_CPUFREQ_DIR: Final = "/sys/devices/system/cpu/cpufreq/policy0"

HWMON_CPU_THERMAL: Final = "cpu_thermal"
HWMON_RP1_ADC: Final = "rp1_adc"
HWMON_PWMFAN: Final = "pwmfan"
HWMON_RPI_POE_FAN: Final = "rpi_poe_fan"
HWMON_NVME: Final = "nvme"

THERMAL_ZONE_CPU: Final = "cpu-thermal"
COOLING_DEVICE_PWMFAN: Final = "pwm-fan"
COOLING_DEVICE_FAN_TYPES: Final[frozenset[str]] = frozenset(
    {COOLING_DEVICE_PWMFAN, "rpi-poe-fan"}
)


@dataclass(frozen=True, slots=True)
class FanStatus:
    """Raspberry Pi active cooler / PWM fan telemetry."""

    rpm: int | None = None
    pwm: int | None = None
    pwm_percent: float | None = None
    cooling_state: int | None = None
    cooling_max_state: int | None = None


@dataclass(frozen=True, slots=True)
class CpuFrequencyStatus:
    """CPU frequency scaling telemetry from Linux ``cpufreq``."""

    current_mhz: float | None = None
    min_mhz: float | None = None
    max_mhz: float | None = None
    governor: str | None = None


@dataclass(frozen=True, slots=True)
class NvmeThermalStatus:
    """NVMe SSD thermal telemetry from Linux ``hwmon``."""

    temperature_c: float | None = None
    max_c: float | None = None
    crit_c: float | None = None
    alarm: bool | None = None


@dataclass(frozen=True, slots=True)
class HardwareMetrics:
    """Aggregated read-only Raspberry Pi sysfs hardware and thermal telemetry."""

    cpu_temperature_c: float | None = None
    rp1_temperature_c: float | None = None
    fan: FanStatus | None = None
    cpu_frequency: CpuFrequencyStatus | None = None
    nvme: NvmeThermalStatus | None = None


def _read_text(path: Path) -> str | None:
    """Read a stripped UTF-8 sysfs text value or return ``None`` on failure."""
    try:
        value = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as err:
        _LOGGER.debug("Unable to read sysfs file %s: %s", path, err)
        return None
    return value or None


def _read_int(path: Path) -> int | None:
    """Read a base-10 integer sysfs value or return ``None`` on failure."""
    raw = _read_text(path)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        _LOGGER.debug("Invalid integer %r in sysfs file %s", raw, path)
        return None


def _read_millidegrees_c(path: Path) -> float | None:
    """Read a millidegree-Celsius sysfs file and convert to degrees Celsius."""
    raw = _read_int(path)
    if raw is None:
        return None
    return round(raw / 1000.0, 2)


def _read_khz_to_mhz(path: Path) -> float | None:
    """Read a kHz ``cpufreq`` sysfs file and convert to MHz."""
    raw = _read_int(path)
    if raw is None:
        return None
    return round(raw / 1000.0, 1)


def _index_hwmon_by_name(hwmon_root: Path) -> dict[str, Path]:
    """Scan ``hwmon*`` directories once and map device names to paths."""
    try:
        entries = sorted(hwmon_root.iterdir())
    except OSError as err:
        _LOGGER.debug("Unable to list hwmon directory %s: %s", hwmon_root, err)
        return {}

    index: dict[str, Path] = {}
    for entry in entries:
        name_file = entry / "name"
        try:
            if not name_file.is_file():
                continue
            hwmon_name = name_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as err:
            _LOGGER.debug("Skipping unreadable hwmon entry %s: %s", name_file, err)
            continue
        if hwmon_name and hwmon_name not in index:
            index[hwmon_name] = entry

    return index


def find_hwmon_by_name(
    name: str,
    hwmon_dir: str | os.PathLike[str] | None = None,
) -> Path | None:
    """Return the first ``hwmon*`` directory whose ``name`` file matches ``name``."""
    hwmon_root = Path(hwmon_dir) if hwmon_dir is not None else Path(SYSFILE_HWMON_DIR)
    return _index_hwmon_by_name(hwmon_root).get(name)


def _read_cpu_temperature(
    hwmon_index: dict[str, Path],
    thermal_root: Path,
) -> float | None:
    """Read SoC/CPU temperature from ``cpu_thermal`` hwmon or thermal_zone."""
    hwmon = hwmon_index.get(HWMON_CPU_THERMAL)
    if hwmon is not None:
        temp = _read_millidegrees_c(hwmon / "temp1_input")
        if temp is not None:
            return temp

    try:
        entries = sorted(thermal_root.glob("thermal_zone*"))
    except OSError as err:
        _LOGGER.debug("Unable to list thermal directory %s: %s", thermal_root, err)
        return None

    for zone in entries:
        if _read_text(zone / "type") == THERMAL_ZONE_CPU:
            temp = _read_millidegrees_c(zone / "temp")
            if temp is not None:
                return temp

    return None


def _read_fan_status(
    hwmon_index: dict[str, Path],
    thermal_root: Path,
) -> FanStatus | None:
    """Read PWM fan speed, duty cycle, and thermal cooling state."""
    rpm: int | None = None
    pwm: int | None = None
    pwm_percent: float | None = None

    hwmon = hwmon_index.get(HWMON_PWMFAN) or hwmon_index.get(HWMON_RPI_POE_FAN)
    if hwmon is not None:
        rpm = _read_int(hwmon / "fan1_input")
        pwm = _read_int(hwmon / "pwm1")
        if pwm is not None and 0 <= pwm <= 255:
            pwm_percent = round((pwm / 255.0) * 100.0, 1)

    cooling_state: int | None = None
    cooling_max_state: int | None = None
    try:
        cooling_devices = sorted(thermal_root.glob("cooling_device*"))
    except OSError:
        cooling_devices = []

    for device in cooling_devices:
        if _read_text(device / "type") in COOLING_DEVICE_FAN_TYPES:
            cooling_state = _read_int(device / "cur_state")
            cooling_max_state = _read_int(device / "max_state")
            break

    if all(
        value is None
        for value in (rpm, pwm, pwm_percent, cooling_state, cooling_max_state)
    ):
        return None

    return FanStatus(
        rpm=rpm,
        pwm=pwm,
        pwm_percent=pwm_percent,
        cooling_state=cooling_state,
        cooling_max_state=cooling_max_state,
    )


def _read_cpu_frequency(cpufreq_root: Path) -> CpuFrequencyStatus | None:
    """Read CPU scaling frequency and active governor."""
    current_mhz = _read_khz_to_mhz(cpufreq_root / "scaling_cur_freq")
    if current_mhz is None:
        current_mhz = _read_khz_to_mhz(cpufreq_root / "cpuinfo_cur_freq")
    min_mhz = _read_khz_to_mhz(cpufreq_root / "scaling_min_freq")
    max_mhz = _read_khz_to_mhz(cpufreq_root / "scaling_max_freq")
    governor = _read_text(cpufreq_root / "scaling_governor")

    if all(value is None for value in (current_mhz, min_mhz, max_mhz, governor)):
        return None

    return CpuFrequencyStatus(
        current_mhz=current_mhz,
        min_mhz=min_mhz,
        max_mhz=max_mhz,
        governor=governor,
    )


def _read_nvme_thermal(hwmon_index: dict[str, Path]) -> NvmeThermalStatus | None:
    """Read NVMe SSD composite temperature and thresholds."""
    hwmon = hwmon_index.get(HWMON_NVME)
    if hwmon is None:
        return None

    temperature_c = _read_millidegrees_c(hwmon / "temp1_input")
    max_c = _read_millidegrees_c(hwmon / "temp1_max")
    crit_c = _read_millidegrees_c(hwmon / "temp1_crit")
    raw_alarm = _read_text(hwmon / "temp1_alarm")
    alarm: bool | None = None
    if raw_alarm in ("0", "1"):
        alarm = raw_alarm == "1"

    if all(value is None for value in (temperature_c, max_c, crit_c, alarm)):
        return None

    return NvmeThermalStatus(
        temperature_c=temperature_c,
        max_c=max_c,
        crit_c=crit_c,
        alarm=alarm,
    )


def get_hardware_metrics(
    *,
    hwmon_dir: str | os.PathLike[str] | None = None,
    thermal_dir: str | os.PathLike[str] | None = None,
    cpufreq_dir: str | os.PathLike[str] | None = None,
) -> HardwareMetrics:
    """Read available Raspberry Pi thermal, fan, CPU frequency, and NVMe metrics.

    Each sensor is auto-discovered from read-only Linux sysfs and gracefully
    returned as ``None`` when absent on the current board or container.
    """
    hwmon_root = Path(hwmon_dir) if hwmon_dir is not None else Path(SYSFILE_HWMON_DIR)
    thermal_root = (
        Path(thermal_dir) if thermal_dir is not None else Path(SYSFILE_THERMAL_DIR)
    )
    cpufreq_root = (
        Path(cpufreq_dir) if cpufreq_dir is not None else Path(SYSFILE_CPUFREQ_DIR)
    )

    hwmon_index = _index_hwmon_by_name(hwmon_root)
    cpu_temperature_c = _read_cpu_temperature(hwmon_index, thermal_root)

    rp1_temperature_c: float | None = None
    rp1_hwmon = hwmon_index.get(HWMON_RP1_ADC)
    if rp1_hwmon is not None:
        rp1_temperature_c = _read_millidegrees_c(rp1_hwmon / "temp1_input")

    fan = _read_fan_status(hwmon_index, thermal_root)
    cpu_frequency = _read_cpu_frequency(cpufreq_root)
    nvme = _read_nvme_thermal(hwmon_index)

    return HardwareMetrics(
        cpu_temperature_c=cpu_temperature_c,
        rp1_temperature_c=rp1_temperature_c,
        fan=fan,
        cpu_frequency=cpu_frequency,
        nvme=nvme,
    )
