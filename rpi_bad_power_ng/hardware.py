"""Read-only Linux sysfs thermal, cooling fan, CPU frequency, NVMe & RTC telemetry."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import re
from typing import TYPE_CHECKING, Final

from rpi_bad_power_ng.vcio import PmicMetrics, get_pmic_metrics

if TYPE_CHECKING:
    import os

_LOGGER = logging.getLogger("rpi_bad_power")

SYSFILE_HWMON_DIR: Final = "/sys/class/hwmon"
SYSFILE_THERMAL_DIR: Final = "/sys/class/thermal"
SYSFILE_CPUFREQ_DIR: Final = "/sys/devices/system/cpu/cpufreq/policy0"
SYSFILE_RTC_DIR: Final = "/sys/class/rtc/rtc0"
SYSFILE_NVME_DIR: Final = "/sys/class/nvme/nvme0"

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

_TRIP_POINT_RE: Final = re.compile(r"^trip_point_(\d+)_temp$")
_NVME_TEMP_RE: Final = re.compile(r"^temp(\d+)_input$")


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
class ThermalTripPoint:
    """Thermal zone trip point metadata."""

    trip_type: str
    temp_c: float
    hysteresis_c: float | None = None


@dataclass(frozen=True, slots=True)
class RtcBatteryStatus:
    """Raspberry Pi 5 RTC backup battery sysfs readings."""

    battery_voltage_v: float | None = None
    charging_voltage_v: float | None = None
    charging_voltage_min_v: float | None = None
    charging_voltage_max_v: float | None = None


@dataclass(frozen=True, slots=True)
class NvmeThermalStatus:
    """NVMe SSD thermal and controller telemetry from Linux sysfs."""

    temperature_c: float | None = None
    max_c: float | None = None
    crit_c: float | None = None
    alarm: bool | None = None
    sensor_temperatures_c: tuple[float, ...] = ()
    model: str | None = None
    firmware_rev: str | None = None
    state: str | None = None
    pcie_link_speed: str | None = None
    pcie_link_width: int | None = None
    pcie_max_link_speed: str | None = None
    pcie_max_link_width: int | None = None


@dataclass(frozen=True, slots=True)
class HardwareMetrics:
    """Aggregated read-only Raspberry Pi sysfs hardware and thermal telemetry."""

    cpu_temperature_c: float | None = None
    rp1_temperature_c: float | None = None
    fan: FanStatus | None = None
    cpu_frequency: CpuFrequencyStatus | None = None
    nvme: NvmeThermalStatus | None = None
    cpu_trip_points: tuple[ThermalTripPoint, ...] = ()
    rtc_battery: RtcBatteryStatus | None = None
    pmic: PmicMetrics | None = None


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


def _read_microvolts_v(path: Path) -> float | None:
    """Read a microvolt sysfs file and convert to volts."""
    raw = _read_int(path)
    if raw is None:
        return None
    return round(raw / 1_000_000.0, 3)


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


def _read_cpu_trip_points(zone: Path) -> tuple[ThermalTripPoint, ...]:
    """Read sorted trip points from a thermal zone directory."""
    try:
        temp_files = list(zone.glob("trip_point_*_temp"))
    except OSError as err:
        _LOGGER.debug("Unable to list trip points in %s: %s", zone, err)
        return ()

    indexed: list[tuple[int, ThermalTripPoint]] = []
    for temp_file in temp_files:
        match = _TRIP_POINT_RE.match(temp_file.name)
        if match is None:
            continue
        idx = int(match.group(1))
        temp_c = _read_millidegrees_c(temp_file)
        trip_type = _read_text(zone / f"trip_point_{idx}_type")
        if temp_c is None or trip_type is None:
            continue
        hyst_c = _read_millidegrees_c(zone / f"trip_point_{idx}_hyst")
        indexed.append(
            (
                idx,
                ThermalTripPoint(
                    trip_type=trip_type, temp_c=temp_c, hysteresis_c=hyst_c
                ),
            )
        )

    indexed.sort(key=lambda item: item[0])
    return tuple(point for _, point in indexed)


def _read_cpu_thermal(
    hwmon_index: dict[str, Path],
    thermal_root: Path,
) -> tuple[float | None, tuple[ThermalTripPoint, ...]]:
    """Read SoC/CPU temperature and thermal zone trip points."""
    cpu_temp: float | None = None
    hwmon = hwmon_index.get(HWMON_CPU_THERMAL)
    if hwmon is not None:
        cpu_temp = _read_millidegrees_c(hwmon / "temp1_input")

    trip_points: tuple[ThermalTripPoint, ...] = ()
    try:
        entries = sorted(thermal_root.glob("thermal_zone*"))
    except OSError as err:
        _LOGGER.debug("Unable to list thermal directory %s: %s", thermal_root, err)
        return (cpu_temp, ())

    for zone in entries:
        if _read_text(zone / "type") == THERMAL_ZONE_CPU:
            if cpu_temp is None:
                cpu_temp = _read_millidegrees_c(zone / "temp")
            if not trip_points:
                trip_points = _read_cpu_trip_points(zone)

    return (cpu_temp, trip_points)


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


def _read_nvme_sensor_temps(hwmon: Path) -> tuple[float, ...]:
    """Read secondary NVMe hwmon temperatures (``temp2_input``, ``temp3_input``...)."""
    try:
        temp_files = list(hwmon.glob("temp*_input"))
    except OSError as err:
        _LOGGER.debug("Unable to list NVMe hwmon temps in %s: %s", hwmon, err)
        return ()

    indexed: list[tuple[int, float]] = []
    for temp_file in temp_files:
        match = _NVME_TEMP_RE.match(temp_file.name)
        if match is None:
            continue
        idx = int(match.group(1))
        if idx <= 1:
            continue
        temp = _read_millidegrees_c(temp_file)
        if temp is not None:
            indexed.append((idx, temp))

    indexed.sort(key=lambda item: item[0])
    return tuple(temp for _, temp in indexed)


def _read_nvme_thermal(
    hwmon_index: dict[str, Path],
    nvme_root: Path,
) -> NvmeThermalStatus | None:
    """Read NVMe SSD composite temperature, thresholds, and controller metadata."""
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

    sensor_temperatures_c = _read_nvme_sensor_temps(hwmon)
    model = _read_text(nvme_root / "model")
    firmware_rev = _read_text(nvme_root / "firmware_rev")
    state = _read_text(nvme_root / "state")
    pcie_dir = nvme_root / "device"
    pcie_link_speed = _read_text(pcie_dir / "current_link_speed")
    pcie_link_width = _read_int(pcie_dir / "current_link_width")
    pcie_max_link_speed = _read_text(pcie_dir / "max_link_speed")
    pcie_max_link_width = _read_int(pcie_dir / "max_link_width")

    if (
        all(
            value is None
            for value in (
                temperature_c,
                max_c,
                crit_c,
                alarm,
                model,
                firmware_rev,
                state,
                pcie_link_speed,
                pcie_link_width,
                pcie_max_link_speed,
                pcie_max_link_width,
            )
        )
        and not sensor_temperatures_c
    ):
        return None

    return NvmeThermalStatus(
        temperature_c=temperature_c,
        max_c=max_c,
        crit_c=crit_c,
        alarm=alarm,
        sensor_temperatures_c=sensor_temperatures_c,
        model=model,
        firmware_rev=firmware_rev,
        state=state,
        pcie_link_speed=pcie_link_speed,
        pcie_link_width=pcie_link_width,
        pcie_max_link_speed=pcie_max_link_speed,
        pcie_max_link_width=pcie_max_link_width,
    )


def _read_rtc_battery(rtc_root: Path) -> RtcBatteryStatus | None:
    """Read Raspberry Pi 5 RTC backup battery sysfs voltages."""
    battery_voltage_v = _read_microvolts_v(rtc_root / "battery_voltage")
    charging_voltage_v = _read_microvolts_v(rtc_root / "charging_voltage")
    if battery_voltage_v is None and charging_voltage_v is None:
        return None

    return RtcBatteryStatus(
        battery_voltage_v=battery_voltage_v,
        charging_voltage_v=charging_voltage_v,
        charging_voltage_min_v=_read_microvolts_v(rtc_root / "charging_voltage_min"),
        charging_voltage_max_v=_read_microvolts_v(rtc_root / "charging_voltage_max"),
    )


def get_hardware_metrics(
    *,
    hwmon_dir: str | os.PathLike[str] | None = None,
    thermal_dir: str | os.PathLike[str] | None = None,
    cpufreq_dir: str | os.PathLike[str] | None = None,
    rtc_dir: str | os.PathLike[str] | None = None,
    nvme_dir: str | os.PathLike[str] | None = None,
    include_pmic: bool = False,
    vcio_device_path: str | os.PathLike[str] | None = None,
) -> HardwareMetrics:
    """Read available Raspberry Pi thermal, fan, CPU freq, NVMe, RTC & PMIC metrics.

    Each sensor is auto-discovered from read-only Linux sysfs (plus optional
    ``/dev/vcio`` PMIC mailbox polling when ``include_pmic=True``) and
    gracefully returned as ``None`` when absent on the current board or
    container.
    """
    hwmon_root = Path(hwmon_dir) if hwmon_dir is not None else Path(SYSFILE_HWMON_DIR)
    thermal_root = (
        Path(thermal_dir) if thermal_dir is not None else Path(SYSFILE_THERMAL_DIR)
    )
    cpufreq_root = (
        Path(cpufreq_dir) if cpufreq_dir is not None else Path(SYSFILE_CPUFREQ_DIR)
    )
    rtc_root = Path(rtc_dir) if rtc_dir is not None else Path(SYSFILE_RTC_DIR)
    nvme_root = Path(nvme_dir) if nvme_dir is not None else Path(SYSFILE_NVME_DIR)

    hwmon_index = _index_hwmon_by_name(hwmon_root)
    cpu_temperature_c, cpu_trip_points = _read_cpu_thermal(hwmon_index, thermal_root)

    rp1_temperature_c: float | None = None
    rp1_hwmon = hwmon_index.get(HWMON_RP1_ADC)
    if rp1_hwmon is not None:
        rp1_temperature_c = _read_millidegrees_c(rp1_hwmon / "temp1_input")

    fan = _read_fan_status(hwmon_index, thermal_root)
    cpu_frequency = _read_cpu_frequency(cpufreq_root)
    nvme = _read_nvme_thermal(hwmon_index, nvme_root)
    rtc_battery = _read_rtc_battery(rtc_root)
    pmic = get_pmic_metrics(device_path=vcio_device_path) if include_pmic else None

    return HardwareMetrics(
        cpu_temperature_c=cpu_temperature_c,
        rp1_temperature_c=rp1_temperature_c,
        fan=fan,
        cpu_frequency=cpu_frequency,
        nvme=nvme,
        cpu_trip_points=cpu_trip_points,
        rtc_battery=rtc_battery,
        pmic=pmic,
    )
