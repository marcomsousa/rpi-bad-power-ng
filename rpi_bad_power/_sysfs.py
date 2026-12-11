"""Compatibility re-exports for :mod:`rpi_bad_power_ng._sysfs`."""

from __future__ import annotations

from rpi_bad_power_ng._sysfs import is_readable_file, parse_alarm_value

__all__ = ["is_readable_file", "parse_alarm_value"]
