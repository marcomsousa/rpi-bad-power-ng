"""Raspberry Pi board identity and revision decoding from procfs/devicetree."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import platform
import struct
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import os

_LOGGER = logging.getLogger("rpi_bad_power")

PROC_CPUINFO: Final = "/proc/cpuinfo"
DEVICETREE_DIR: Final = "/sys/firmware/devicetree/base"

_NEW_STYLE_REVISION_FLAG: Final = 1 << 23

_MEMORY_MB_MAP: Final[dict[int, int]] = {
    0: 256,
    1: 512,
    2: 1024,
    3: 2048,
    4: 4096,
    5: 8192,
    6: 16384,
}

_MANUFACTURER_MAP: Final[dict[int, str]] = {
    0: "Sony UK",
    1: "Egoman",
    2: "Embest",
    3: "Sony Japan",
    4: "Embest",
    5: "Stadium",
}

_PROCESSOR_MAP: Final[dict[int, str]] = {
    0: "BCM2835",
    1: "BCM2836",
    2: "BCM2837",
    3: "BCM2711",
    4: "BCM2712",
}


@dataclass(frozen=True, slots=True)
class BoardInfo:
    """Raspberry Pi hardware identity read from procfs, Device Tree, and kernel."""

    model: str | None = None
    revision: str | None = None
    serial_number: str | None = None
    kernel_version: str | None = None
    memory_mb: int | None = None
    manufacturer: str | None = None
    processor: str | None = None
    pcb_revision: str | None = None
    psu_max_current_ma: int | None = None


def decode_revision(
    revision: str | None,
) -> tuple[int | None, str | None, str | None, str | None]:
    """Decode a new-style Raspberry Pi hex revision code.

    Returns ``(memory_mb, manufacturer, processor, pcb_revision)`` when
    ``revision`` is a valid new-style revision code (bit 23 set), otherwise
    a tuple of ``None`` values.
    """
    if not revision:
        return (None, None, None, None)

    cleaned = revision.strip()
    try:
        code = int(cleaned, base=16)
    except ValueError:
        return (None, None, None, None)

    if code < 0 or not (code & _NEW_STYLE_REVISION_FLAG):
        return (None, None, None, None)

    memory_mb = _MEMORY_MB_MAP.get((code >> 20) & 0x7)
    manufacturer = _MANUFACTURER_MAP.get((code >> 16) & 0xF)
    processor = _PROCESSOR_MAP.get((code >> 12) & 0xF)
    pcb_revision = f"1.{code & 0xF}"
    return (memory_mb, manufacturer, processor, pcb_revision)


def _read_devicetree_text(path: Path) -> str | None:
    """Read a NUL-terminated UTF-8 string from a Device Tree file."""
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        _LOGGER.debug("Unable to read devicetree file %s: %s", path, err)
        return None
    cleaned = raw.replace("\x00", "").strip()
    return cleaned or None


def _read_devicetree_u32(path: Path) -> int | None:
    """Read a big-endian 32-bit unsigned integer from a Device Tree file."""
    try:
        raw = path.read_bytes()
    except OSError as err:
        _LOGGER.debug("Unable to read devicetree binary file %s: %s", path, err)
        return None
    if len(raw) != 4:
        _LOGGER.debug("Unexpected byte length %d in devicetree file %s", len(raw), path)
        return None
    value: int = struct.unpack(">I", raw)[0]
    return value if value > 0 else None


def _parse_cpuinfo(path: Path) -> tuple[str | None, str | None, str | None]:
    """Extract ``(model, revision, serial_number)`` from ``/proc/cpuinfo``."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        _LOGGER.debug("Unable to read cpuinfo %s: %s", path, err)
        return (None, None, None)

    model: str | None = None
    revision: str | None = None
    serial_number: str | None = None

    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key_cleaned = key.strip()
        val_cleaned = value.strip()
        if not val_cleaned:
            continue
        if key_cleaned == "Model":
            model = val_cleaned
        elif key_cleaned == "Revision":
            revision = val_cleaned
        elif key_cleaned == "Serial":
            serial_number = val_cleaned

    return (model, revision, serial_number)


def get_board_info(
    *,
    cpuinfo_path: str | os.PathLike[str] | None = None,
    devicetree_dir: str | os.PathLike[str] | None = None,
    kernel_version: str | None = None,
) -> BoardInfo:
    """Read Raspberry Pi board identity safely without raising on missing files.

    Prefers ``/proc/cpuinfo`` (universally readable inside Docker and HAOS
    containers) and falls back to ``/sys/firmware/devicetree/base/`` when
    available.
    """
    cpuinfo = Path(cpuinfo_path) if cpuinfo_path is not None else Path(PROC_CPUINFO)
    dt_root = (
        Path(devicetree_dir) if devicetree_dir is not None else Path(DEVICETREE_DIR)
    )

    model, revision, serial_number = _parse_cpuinfo(cpuinfo)
    if model is None:
        model = _read_devicetree_text(dt_root / "model")
    if serial_number is None:
        serial_number = _read_devicetree_text(dt_root / "serial-number")

    psu_max_current_ma = _read_devicetree_u32(
        dt_root / "chosen" / "power" / "max_current"
    )
    resolved_kernel = (
        kernel_version if kernel_version is not None else (platform.release() or None)
    )
    memory_mb, manufacturer, processor, pcb_revision = decode_revision(revision)

    return BoardInfo(
        model=model,
        revision=revision,
        serial_number=serial_number,
        kernel_version=resolved_kernel,
        memory_mb=memory_mb,
        manufacturer=manufacturer,
        processor=processor,
        pcb_revision=pcb_revision,
        psu_max_current_ma=psu_max_current_ma,
    )
