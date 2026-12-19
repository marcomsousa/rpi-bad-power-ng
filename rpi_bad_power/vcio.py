"""Compatibility re-exports for :mod:`rpi_bad_power_ng.vcio`."""

from __future__ import annotations

from rpi_bad_power_ng.vcio import (
    DEV_VCIO,
    GENCMD_BUFFER_SIZE,
    IOCTL_MBOX_PROPERTY,
    MBOX_MAJOR,
    RPI_FIRMWARE_GET_GENCMD_RESULT,
    RPI_FIRMWARE_STATUS_SUCCESS,
    PmicMetrics,
    PmicRail,
    get_pmic_metrics,
    get_vcio_throttled_status,
    parse_pmic_read_adc,
    run_vcio_gencmd,
)

__all__ = [
    "DEV_VCIO",
    "GENCMD_BUFFER_SIZE",
    "IOCTL_MBOX_PROPERTY",
    "MBOX_MAJOR",
    "RPI_FIRMWARE_GET_GENCMD_RESULT",
    "RPI_FIRMWARE_STATUS_SUCCESS",
    "PmicMetrics",
    "PmicRail",
    "get_pmic_metrics",
    "get_vcio_throttled_status",
    "parse_pmic_read_adc",
    "run_vcio_gencmd",
]
