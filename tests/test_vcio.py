"""Tests for pure-Python /dev/vcio VideoCore mailbox client and PMIC parsing."""

from __future__ import annotations

import errno
import struct
from typing import TYPE_CHECKING

import rpi_bad_power
import rpi_bad_power_ng
from rpi_bad_power_ng import (
    PmicRail,
    ThrottledStatus,
    get_pmic_metrics,
    get_vcio_throttled_status,
    parse_pmic_read_adc,
    run_vcio_gencmd,
)
from rpi_bad_power_ng.vcio import (
    GENCMD_BUFFER_SIZE,
    IOCTL_MBOX_PROPERTY,
    RPI_FIRMWARE_GET_GENCMD_RESULT,
    RPI_FIRMWARE_STATUS_SUCCESS,
)

if TYPE_CHECKING:
    import pytest

REAL_RPI5_PMIC_OUTPUT = """\
 3V7_WL_SW_A current(0)=0.00195186A
   3V3_SYS_A current(1)=0.15029320A
   1V8_SYS_A current(2)=0.20494530A
  DDR_VDD2_A current(3)=0.00683151A
  DDR_VDDQ_A current(4)=0.00000000A
   1V1_SYS_A current(5)=0.22934360A
    0V8_SW_A current(6)=0.36304600A
  VDD_CORE_A current(7)=1.12518000A
   3V3_DAC_A current(17)=0.00000000A
   3V3_ADC_A current(18)=0.00006105A
   0V8_AON_A current(16)=0.00262515A
      HDMI_A current(22)=0.02673990A
 3V7_WL_SW_V volt(8)=3.71648000V
   3V3_SYS_V volt(9)=3.32766400V
   1V8_SYS_V volt(10)=1.80561500V
  DDR_VDD2_V volt(11)=1.11208700V
  DDR_VDDQ_V volt(12)=0.60512760V
   1V1_SYS_V volt(13)=1.10659200V
    0V8_SW_V volt(14)=0.80036550V
  VDD_CORE_V volt(15)=0.92915660V
   3V3_DAC_V volt(20)=3.31593100V
   3V3_ADC_V volt(21)=3.31409900V
   0V8_AON_V volt(19)=0.80029220V
      HDMI_V volt(23)=5.09200000V
     EXT5V_V volt(24)=5.10406000V
      BATT_V volt(25)=0.00000000V
"""


def _make_fake_ioctl(
    response_text: str,
    *,
    mbox_status: int = RPI_FIRMWARE_STATUS_SUCCESS,
    firmware_error: int = 0,
    expected_cmd: str | None = None,
) -> tuple[object, list[int]]:
    closed: list[int] = []

    def _ioctl(fd: int, request: int, buf: bytearray, mutate: bool) -> int:
        assert fd == 42
        assert request == IOCTL_MBOX_PROPERTY
        assert mutate is True
        tag: int = struct.unpack_from("<I", buf, 8)[0]
        assert tag == RPI_FIRMWARE_GET_GENCMD_RESULT
        if expected_cmd is not None:
            sent = bytes(buf[24 : 24 + GENCMD_BUFFER_SIZE]).split(b"\x00", 1)[0]
            assert sent.decode("ascii") == expected_cmd
        struct.pack_into("<I", buf, 4, mbox_status)
        struct.pack_into("<I", buf, 20, firmware_error)
        encoded = response_text.encode("utf-8") + b"\x00"
        buf[24 : 24 + GENCMD_BUFFER_SIZE] = b"\x00" * GENCMD_BUFFER_SIZE
        buf[24 : 24 + len(encoded)] = encoded
        return 0

    return _ioctl, closed


def test_parse_pmic_read_adc_real_rpi5_output() -> None:
    metrics = parse_pmic_read_adc(REAL_RPI5_PMIC_OUTPUT)
    assert metrics is not None
    assert metrics.ext5v_v == 5.104
    assert metrics.vdd_core_v == 0.9292
    assert metrics.vdd_core_a == 1.125
    assert metrics.batt_v == 0.0
    assert metrics.total_power_w == 2.613
    assert len(metrics.rails) == 14

    rails_by_name = {rail.name: rail for rail in metrics.rails}
    assert rails_by_name["EXT5V"].power_w is None
    assert rails_by_name["VDD_CORE"].power_w == round(0.92915660 * 1.12518000, 4)
    assert PmicRail(name="ONLY_A", current_a=1.0).power_w is None


def test_parse_pmic_read_adc_empty_and_voltage_only() -> None:
    assert parse_pmic_read_adc("") is None
    assert parse_pmic_read_adc("not valid pmic output\n") is None

    voltage_only = parse_pmic_read_adc("     EXT5V_V volt(24)=5.01234000V\n")
    assert voltage_only is not None
    assert voltage_only.ext5v_v == 5.012
    assert voltage_only.total_power_w is None
    assert voltage_only.vdd_core_v is None


def test_run_vcio_gencmd_success_and_error_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_ioctl, closed = _make_fake_ioctl(
        "throttled=0x50005\n", expected_cmd="get_throttled"
    )
    result = run_vcio_gencmd(
        "get_throttled",
        device_path="/dev/fake_vcio",
        ioctl_fn=fake_ioctl,  # type: ignore[arg-type]
        open_fn=lambda _path, _flags: 42,
        close_fn=closed.append,
    )
    assert result == "throttled=0x50005"
    assert closed == [42]

    # Empty, non-ASCII, and oversized commands
    assert run_vcio_gencmd("   ") is None
    assert run_vcio_gencmd("héllo") is None
    assert run_vcio_gencmd("a" * GENCMD_BUFFER_SIZE) is None

    # Missing fcntl module
    monkeypatch.setattr(rpi_bad_power_ng.vcio, "_fcntl", None)
    assert run_vcio_gencmd("get_throttled") is None

    # open() raises OSError
    def _fail_open(_path: str, _flags: int) -> int:
        raise PermissionError(errno.EACCES, "denied")

    assert (
        run_vcio_gencmd(
            "get_throttled",
            ioctl_fn=fake_ioctl,  # type: ignore[arg-type]
            open_fn=_fail_open,
        )
        is None
    )

    # ioctl() raises OSError and close() raises OSError (suppressed cleanly)
    def _fail_ioctl(_fd: int, _req: int, _buf: bytearray, _mut: bool) -> int:
        raise OSError(errno.ENOTTY, "inappropriate ioctl")

    def _fail_close(_fd: int) -> None:
        raise OSError(errno.EBADF, "bad fd")

    assert (
        run_vcio_gencmd(
            "get_throttled",
            ioctl_fn=_fail_ioctl,
            open_fn=lambda _path, _flags: 42,
            close_fn=_fail_close,
        )
        is None
    )

    # Non-success mailbox status
    bad_status_ioctl, closed2 = _make_fake_ioctl("ok", mbox_status=0x80000001)
    assert (
        run_vcio_gencmd(
            "get_throttled",
            ioctl_fn=bad_status_ioctl,  # type: ignore[arg-type]
            open_fn=lambda _path, _flags: 42,
            close_fn=closed2.append,
        )
        is None
    )
    assert closed2 == [42]

    # Firmware error code != 0
    fw_err_ioctl, closed3 = _make_fake_ioctl(
        'error=1 error_msg="Command not registered"', firmware_error=0xFFFFFFFF
    )
    assert (
        run_vcio_gencmd(
            "unknown",
            ioctl_fn=fw_err_ioctl,  # type: ignore[arg-type]
            open_fn=lambda _path, _flags: 42,
            close_fn=closed3.append,
        )
        is None
    )
    assert closed3 == [42]


def test_get_pmic_metrics_and_vcio_throttled_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rpi_bad_power_ng.vcio,
        "run_vcio_gencmd",
        lambda cmd, *, device_path=None: (
            REAL_RPI5_PMIC_OUTPUT
            if cmd == "pmic_read_adc"
            else "throttled=0x0"
            if device_path == "/dev/vcio-ok"
            else "0x50005"
            if device_path == "/dev/vcio-raw"
            else "throttled=not-hex"
            if device_path == "/dev/vcio-bad"
            else None
        ),
    )

    pmic = get_pmic_metrics()
    assert pmic is not None
    assert pmic.ext5v_v == 5.104
    assert rpi_bad_power.get_pmic_metrics is get_pmic_metrics

    assert get_vcio_throttled_status(device_path="/dev/vcio-ok") == (
        ThrottledStatus.from_int(0)
    )
    assert get_vcio_throttled_status(device_path="/dev/vcio-raw") == (
        ThrottledStatus.from_hex("0x50005")
    )
    assert get_vcio_throttled_status(device_path="/dev/vcio-bad") is None
    assert get_vcio_throttled_status(device_path="/dev/vcio-missing") is None

    monkeypatch.setattr(
        rpi_bad_power_ng.vcio,
        "run_vcio_gencmd",
        lambda _cmd, **_kwargs: None,
    )
    assert get_pmic_metrics() is None
