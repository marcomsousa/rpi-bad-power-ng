"""Pure-Python ``/dev/vcio`` VideoCore mailbox client (zero external dependencies).

Executes read-only VideoCore firmware ``gencmd`` queries such as
``pmic_read_adc`` and ``get_throttled`` directly via Linux ``ioctl`` on
``/dev/vcio`` without requiring ``vcgencmd`` or third-party packages.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
import re
import struct
from typing import TYPE_CHECKING, Any, Final

from rpi_bad_power_ng.throttled import ThrottledStatus

_fcntl: Any
try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    _fcntl = None

if TYPE_CHECKING:
    from collections.abc import Callable

_LOGGER = logging.getLogger("rpi_bad_power")

DEV_VCIO: Final = "/dev/vcio"
MBOX_MAJOR: Final = 100
RPI_FIRMWARE_STATUS_SUCCESS: Final = 0x80000000
RPI_FIRMWARE_GET_GENCMD_RESULT: Final = 0x00030080
GENCMD_BUFFER_SIZE: Final = 2048
IOCTL_MBOX_PROPERTY: Final = (
    0xC0000000 | (struct.calcsize("P") << 16) | (MBOX_MAJOR << 8)
)

_PMIC_LINE_RE: Final = re.compile(
    r"^\s*([A-Za-z0-9_]+?)_(A|V)\s+(?:current|volt)\(\d+\)="
    r"([+-]?\d+(?:\.\d+)?)[AV]\s*$"
)


@dataclass(frozen=True, slots=True)
class PmicRail:
    """Single Raspberry Pi 5 PMIC ADC rail measurement."""

    name: str
    voltage_v: float | None = None
    current_a: float | None = None

    @property
    def power_w(self) -> float | None:
        """Return rail power in watts when both voltage and current are available."""
        if self.voltage_v is None or self.current_a is None:
            return None
        return round(self.voltage_v * self.current_a, 4)


@dataclass(frozen=True, slots=True)
class PmicMetrics:
    """Aggregated Raspberry Pi 5 PMIC telemetry from ``pmic_read_adc``."""

    ext5v_v: float | None = None
    vdd_core_v: float | None = None
    vdd_core_a: float | None = None
    batt_v: float | None = None
    total_power_w: float | None = None
    rails: tuple[PmicRail, ...] = ()


def run_vcio_gencmd(
    command: str,
    *,
    device_path: str | os.PathLike[str] | None = None,
    ioctl_fn: Callable[[int, int, bytearray, bool], object] | None = None,
    open_fn: Callable[[str, int], int] | None = None,
    close_fn: Callable[[int], None] | None = None,
) -> str | None:
    """Execute a firmware ``gencmd`` string through ``/dev/vcio`` mailbox ioctl.

    Returns the decoded response string on success, or ``None`` when the
    mailbox device is unavailable, unreadable, unsupported, or returns an
    error code.
    """
    cleaned = command.strip()
    if not cleaned:
        return None
    try:
        cmd_bytes = cleaned.encode("ascii") + b"\x00"
    except UnicodeEncodeError:
        _LOGGER.debug("Rejected non-ASCII vcio gencmd: %r", command)
        return None

    if len(cmd_bytes) > GENCMD_BUFFER_SIZE:
        _LOGGER.debug("Rejected oversized vcio gencmd (%d bytes)", len(cmd_bytes))
        return None

    if ioctl_fn is None:
        if _fcntl is None:
            return None
        ioctl_impl: Callable[[int, int, bytearray, bool], object] = _fcntl.ioctl
    else:
        ioctl_impl = ioctl_fn

    open_impl = open_fn if open_fn is not None else os.open
    close_impl = close_fn if close_fn is not None else os.close
    target = os.fspath(device_path) if device_path is not None else DEV_VCIO

    val_size = 4 + GENCMD_BUFFER_SIZE
    buf = bytearray(20 + val_size + 4)
    struct.pack_into(
        "<IIIII",
        buf,
        0,
        len(buf),
        0,
        RPI_FIRMWARE_GET_GENCMD_RESULT,
        val_size,
        val_size,
    )
    buf[24 : 24 + len(cmd_bytes)] = cmd_bytes

    open_flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = open_impl(target, open_flags)
    except OSError as err:
        _LOGGER.debug("Unable to open %s: %s", target, err)
        return None

    try:
        ioctl_impl(fd, IOCTL_MBOX_PROPERTY, buf, True)
    except OSError as err:
        _LOGGER.debug("vcio ioctl failed for %r on %s: %s", cleaned, target, err)
        return None
    finally:
        try:
            close_impl(fd)
        except OSError as err:
            _LOGGER.debug("Failed to close %s fd: %s", target, err)

    response_code: int = struct.unpack_from("<I", buf, 4)[0]
    if response_code != RPI_FIRMWARE_STATUS_SUCCESS:
        _LOGGER.debug(
            "Unexpected vcio mailbox status 0x%x for %r", response_code, cleaned
        )
        return None

    firmware_error: int = struct.unpack_from("<I", buf, 20)[0]
    if firmware_error != 0:
        _LOGGER.debug(
            "vcio gencmd %r returned firmware error %d", cleaned, firmware_error
        )
        return None

    raw_response = bytes(buf[24 : 24 + GENCMD_BUFFER_SIZE]).split(b"\x00", 1)[0]
    return raw_response.decode("utf-8", errors="replace").strip()


def parse_pmic_read_adc(raw: str) -> PmicMetrics | None:
    """Parse ``pmic_read_adc`` output into :class:`PmicMetrics`."""
    rail_voltages: dict[str, float] = {}
    rail_currents: dict[str, float] = {}

    for line in raw.splitlines():
        match = _PMIC_LINE_RE.match(line)
        if match is None:
            continue
        rail_name, unit_kind, raw_val = match.groups()
        value = float(raw_val)
        if unit_kind == "V":
            rail_voltages[rail_name] = value
        else:
            rail_currents[rail_name] = value

    all_names = sorted(set(rail_voltages) | set(rail_currents))
    if not all_names:
        return None

    rails = tuple(
        PmicRail(
            name=name,
            voltage_v=rail_voltages.get(name),
            current_a=rail_currents.get(name),
        )
        for name in all_names
    )

    paired_powers = [
        rail.voltage_v * rail.current_a
        for rail in rails
        if rail.voltage_v is not None and rail.current_a is not None
    ]
    total_power_w = round(sum(paired_powers), 3) if paired_powers else None

    ext5v_raw = rail_voltages.get("EXT5V")
    vdd_core_v_raw = rail_voltages.get("VDD_CORE")
    vdd_core_a_raw = rail_currents.get("VDD_CORE")
    batt_raw = rail_voltages.get("BATT")

    return PmicMetrics(
        ext5v_v=round(ext5v_raw, 3) if ext5v_raw is not None else None,
        vdd_core_v=round(vdd_core_v_raw, 4) if vdd_core_v_raw is not None else None,
        vdd_core_a=round(vdd_core_a_raw, 3) if vdd_core_a_raw is not None else None,
        batt_v=round(batt_raw, 3) if batt_raw is not None else None,
        total_power_w=total_power_w,
        rails=rails,
    )


def get_pmic_metrics(
    *,
    device_path: str | os.PathLike[str] | None = None,
) -> PmicMetrics | None:
    """Query Raspberry Pi 5 PMIC ADC rails via ``/dev/vcio``."""
    raw = run_vcio_gencmd("pmic_read_adc", device_path=device_path)
    if not raw:
        return None
    return parse_pmic_read_adc(raw)


def get_vcio_throttled_status(
    *,
    device_path: str | os.PathLike[str] | None = None,
) -> ThrottledStatus | None:
    """Query and decode firmware ``get_throttled`` bitmask via ``/dev/vcio``."""
    raw = run_vcio_gencmd("get_throttled", device_path=device_path)
    if not raw:
        return None
    _, sep, remainder = raw.partition("=")
    hex_value = remainder.strip() if sep else raw.strip()
    try:
        return ThrottledStatus.from_hex(hex_value)
    except ValueError as err:
        _LOGGER.debug("Invalid vcio get_throttled value %r: %s", raw, err)
        return None
