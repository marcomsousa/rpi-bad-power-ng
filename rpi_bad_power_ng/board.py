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
_RPI_OFFICIAL_PSU_USB_VID: Final = 0x2E8A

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
class UsbPdPdo:
    """Decoded fixed USB-PD Power Data Object advertised by a PSU."""

    voltage_mv: int
    max_current_ma: int
    raw: int

    @property
    def label(self) -> str:
        """Return a human-readable profile string (e.g. ``'5V/5A'``)."""
        return f"{self.voltage_mv / 1000:g}V/{self.max_current_ma / 1000:g}A"


@dataclass(frozen=True, slots=True)
class PowerSupplyInfo:
    """Raspberry Pi 5 Device Tree power-supply negotiation metadata."""

    max_current_ma: int | None = None
    usb_max_current_enabled: bool | None = None
    usb_over_current_detected: bool | None = None
    sd_over_current_detected: bool | None = None
    power_reset: int | None = None
    official_rpi_psu: bool | None = None
    usb_pd_pdos: tuple[UsbPdPdo, ...] = ()


@dataclass(frozen=True, slots=True)
class BootloaderInfo:
    """Raspberry Pi bootloader metadata from ``/chosen/bootloader``."""

    version: str | None = None
    build_timestamp: int | None = None
    update_timestamp: int | None = None
    reset_status: int | None = None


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
    power_supply: PowerSupplyInfo | None = None
    bootloader: BootloaderInfo | None = None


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


def _read_devicetree_u32_raw(path: Path) -> int | None:
    """Read a big-endian 32-bit unsigned integer (including 0) from Device Tree."""
    try:
        raw = path.read_bytes()
    except OSError as err:
        _LOGGER.debug("Unable to read devicetree binary file %s: %s", path, err)
        return None
    if len(raw) != 4:
        _LOGGER.debug("Unexpected byte length %d in devicetree file %s", len(raw), path)
        return None
    value: int = struct.unpack(">I", raw)[0]
    return value


def _read_devicetree_u32(path: Path) -> int | None:
    """Read a positive big-endian 32-bit unsigned integer from a Device Tree file."""
    value = _read_devicetree_u32_raw(path)
    return value if value is not None and value > 0 else None


def _read_devicetree_bool(path: Path) -> bool | None:
    """Read a big-endian u32 Device Tree flag as a boolean."""
    value = _read_devicetree_u32_raw(path)
    if value is None:
        return None
    return value != 0


def _parse_usb_pd_pdos(raw: bytes) -> tuple[UsbPdPdo, ...]:
    """Decode fixed supply Power Data Objects from raw Device Tree bytes."""
    pdos: list[UsbPdPdo] = []
    usable_len = len(raw) - (len(raw) % 4)
    for offset in range(0, usable_len, 4):
        pdo: int = struct.unpack_from(">I", raw, offset)[0]
        if pdo == 0:
            continue
        # Only decode fixed supply PDOs (bits 31:30 == 00)
        if ((pdo >> 30) & 0x3) != 0:
            continue
        voltage_mv = ((pdo >> 10) & 0x3FF) * 50
        max_current_ma = (pdo & 0x3FF) * 10
        if voltage_mv > 0 and max_current_ma > 0:
            pdos.append(
                UsbPdPdo(voltage_mv=voltage_mv, max_current_ma=max_current_ma, raw=pdo)
            )
    return tuple(pdos)


def _read_official_rpi_psu(path: Path) -> bool | None:
    """Return True if ``rpi_power_supply`` matches Raspberry Pi USB VID 0x2E8A."""
    try:
        raw = path.read_bytes()
    except OSError as err:
        _LOGGER.debug("Unable to read devicetree file %s: %s", path, err)
        return None
    if len(raw) < 4:
        return None
    vid: int = struct.unpack_from(">I", raw, 0)[0]
    if vid == 0:
        return None
    return vid == _RPI_OFFICIAL_PSU_USB_VID


def _read_power_supply_info(dt_root: Path) -> PowerSupplyInfo | None:
    """Read ``/chosen/power/*`` negotiation metadata from Device Tree."""
    power_dir = dt_root / "chosen" / "power"
    max_current_ma = _read_devicetree_u32(power_dir / "max_current")
    usb_max_current_enabled = _read_devicetree_bool(
        power_dir / "usb_max_current_enable"
    )
    usb_over_current_detected = _read_devicetree_bool(
        power_dir / "usb_over_current_detected"
    )
    sd_over_current_detected = _read_devicetree_bool(power_dir / "sd_overcurrent")
    power_reset = _read_devicetree_u32_raw(power_dir / "power_reset")
    official_rpi_psu = _read_official_rpi_psu(power_dir / "rpi_power_supply")

    usb_pd_pdos: tuple[UsbPdPdo, ...] = ()
    pdo_path = power_dir / "usbpd_power_data_objects"
    try:
        pdo_bytes = pdo_path.read_bytes()
    except OSError as err:
        _LOGGER.debug("Unable to read devicetree file %s: %s", pdo_path, err)
    else:
        usb_pd_pdos = _parse_usb_pd_pdos(pdo_bytes)

    if (
        all(
            value is None
            for value in (
                max_current_ma,
                usb_max_current_enabled,
                usb_over_current_detected,
                sd_over_current_detected,
                power_reset,
                official_rpi_psu,
            )
        )
        and not usb_pd_pdos
    ):
        return None

    return PowerSupplyInfo(
        max_current_ma=max_current_ma,
        usb_max_current_enabled=usb_max_current_enabled,
        usb_over_current_detected=usb_over_current_detected,
        sd_over_current_detected=sd_over_current_detected,
        power_reset=power_reset,
        official_rpi_psu=official_rpi_psu,
        usb_pd_pdos=usb_pd_pdos,
    )


def _read_bootloader_info(dt_root: Path) -> BootloaderInfo | None:
    """Read ``/chosen/bootloader/*`` metadata from Device Tree."""
    bl_dir = dt_root / "chosen" / "bootloader"
    version = _read_devicetree_text(bl_dir / "version")
    build_timestamp = _read_devicetree_u32(bl_dir / "build-timestamp")
    update_timestamp = _read_devicetree_u32(bl_dir / "update-timestamp")
    reset_status = _read_devicetree_u32_raw(bl_dir / "rsts")

    if all(
        value is None
        for value in (version, build_timestamp, update_timestamp, reset_status)
    ):
        return None

    return BootloaderInfo(
        version=version,
        build_timestamp=build_timestamp,
        update_timestamp=update_timestamp,
        reset_status=reset_status,
    )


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

    power_supply = _read_power_supply_info(dt_root)
    bootloader = _read_bootloader_info(dt_root)
    psu_max_current_ma = (
        power_supply.max_current_ma if power_supply is not None else None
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
        power_supply=power_supply,
        bootloader=bootloader,
    )
