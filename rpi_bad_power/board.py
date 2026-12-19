"""Compatibility re-exports for :mod:`rpi_bad_power_ng.board`."""

from __future__ import annotations

from rpi_bad_power_ng.board import (
    DEVICETREE_DIR,
    PROC_CPUINFO,
    BoardInfo,
    BootloaderInfo,
    PowerSupplyInfo,
    UsbPdPdo,
    decode_revision,
    get_board_info,
)

__all__ = [
    "DEVICETREE_DIR",
    "PROC_CPUINFO",
    "BoardInfo",
    "BootloaderInfo",
    "PowerSupplyInfo",
    "UsbPdPdo",
    "decode_revision",
    "get_board_info",
]
