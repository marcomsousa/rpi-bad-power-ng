"""Compatibility re-exports for :mod:`rpi_bad_power_ng.hardware`."""

from __future__ import annotations

from rpi_bad_power_ng.hardware import (
    COOLING_DEVICE_FAN_TYPES,
    COOLING_DEVICE_PWMFAN,
    HWMON_CPU_THERMAL,
    HWMON_NVME,
    HWMON_PWMFAN,
    HWMON_RP1_ADC,
    HWMON_RPI_POE_FAN,
    SYSFILE_CPUFREQ_DIR,
    SYSFILE_HWMON_DIR,
    SYSFILE_THERMAL_DIR,
    THERMAL_ZONE_CPU,
    CpuFrequencyStatus,
    FanStatus,
    HardwareMetrics,
    NvmeThermalStatus,
    find_hwmon_by_name,
    get_hardware_metrics,
)

__all__ = [
    "COOLING_DEVICE_FAN_TYPES",
    "COOLING_DEVICE_PWMFAN",
    "HWMON_CPU_THERMAL",
    "HWMON_NVME",
    "HWMON_PWMFAN",
    "HWMON_RP1_ADC",
    "HWMON_RPI_POE_FAN",
    "SYSFILE_CPUFREQ_DIR",
    "SYSFILE_HWMON_DIR",
    "SYSFILE_THERMAL_DIR",
    "THERMAL_ZONE_CPU",
    "CpuFrequencyStatus",
    "FanStatus",
    "HardwareMetrics",
    "NvmeThermalStatus",
    "find_hwmon_by_name",
    "get_hardware_metrics",
]
