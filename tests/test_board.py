"""Tests for Raspberry Pi board identity and revision decoding."""

from __future__ import annotations

import struct
from typing import TYPE_CHECKING

import pytest

from rpi_bad_power_ng import (
    BoardInfo,
    BootloaderInfo,
    PowerSupplyInfo,
    UsbPdPdo,
    decode_revision,
    get_board_info,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("revision", "expected"),
    [
        ("d04170", (8192, "Sony UK", "BCM2712", "1.0")),
        ("c03115", (4096, "Sony UK", "BCM2711", "1.5")),
        ("e04171", (16384, "Sony UK", "BCM2712", "1.1")),
        ("a22082", (1024, "Embest", "BCM2837", "1.2")),
        ("000e", (None, None, None, None)),  # old-style revision (bit 23 unset)
        ("-1", (None, None, None, None)),
        ("not-hex", (None, None, None, None)),
        ("", (None, None, None, None)),
        (None, (None, None, None, None)),
    ],
)
def test_decode_revision(
    revision: str | None,
    expected: tuple[int | None, str | None, str | None, str | None],
) -> None:
    assert decode_revision(revision) == expected


def test_get_board_info_from_rpi5_cpuinfo(tmp_path: Path) -> None:
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text(
        "\n".join(
            [
                "processor\t: 0",
                "Features\t: fp asimd",
                "EmptyKey\t:",
                "LineWithoutColon",
                "Revision\t: d04170",
                "Serial\t\t: 1000000084f7b73c",
                "Model\t\t: Raspberry Pi 5 Model B Rev 1.0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    info = get_board_info(
        cpuinfo_path=cpuinfo,
        devicetree_dir=tmp_path / "missing_dt",
        kernel_version="6.18.59-haos-raspi",
    )

    assert info == BoardInfo(
        model="Raspberry Pi 5 Model B Rev 1.0",
        revision="d04170",
        serial_number="1000000084f7b73c",
        kernel_version="6.18.59-haos-raspi",
        memory_mb=8192,
        manufacturer="Sony UK",
        processor="BCM2712",
        pcb_revision="1.0",
    )


def test_get_board_info_falls_back_to_devicetree(tmp_path: Path) -> None:
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("Revision\t: c03115\n", encoding="utf-8")

    dt_dir = tmp_path / "dt"
    dt_dir.mkdir()
    (dt_dir / "model").write_bytes(b"Raspberry Pi 4 Model B Rev 1.5\x00")
    (dt_dir / "serial-number").write_bytes(b"10000000abcdef01\x00")
    power_dir = dt_dir / "chosen" / "power"
    power_dir.mkdir(parents=True)
    (power_dir / "max_current").write_bytes(struct.pack(">I", 5000))

    info = get_board_info(
        cpuinfo_path=cpuinfo,
        devicetree_dir=dt_dir,
        kernel_version="6.6.31-v8+",
    )

    assert info.model == "Raspberry Pi 4 Model B Rev 1.5"
    assert info.serial_number == "10000000abcdef01"
    assert info.memory_mb == 4096
    assert info.processor == "BCM2711"
    assert info.pcb_revision == "1.5"
    assert info.psu_max_current_ma == 5000


def test_get_board_info_psu_max_current_edge_cases(tmp_path: Path) -> None:
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("Revision\t: d04170\n", encoding="utf-8")

    dt_dir = tmp_path / "dt"
    power_dir = dt_dir / "chosen" / "power"
    power_dir.mkdir(parents=True)

    # 3000 mA USB-PD / default supply
    (power_dir / "max_current").write_bytes(struct.pack(">I", 3000))
    assert (
        get_board_info(cpuinfo_path=cpuinfo, devicetree_dir=dt_dir).psu_max_current_ma
        == 3000
    )

    # Zero value -> None
    (power_dir / "max_current").write_bytes(struct.pack(">I", 0))
    assert (
        get_board_info(cpuinfo_path=cpuinfo, devicetree_dir=dt_dir).psu_max_current_ma
        is None
    )

    # Invalid byte length -> None
    (power_dir / "max_current").write_bytes(b"\x00\x01")
    assert (
        get_board_info(cpuinfo_path=cpuinfo, devicetree_dir=dt_dir).psu_max_current_ma
        is None
    )


def test_get_board_info_handles_missing_and_corrupt_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_cpuinfo = tmp_path / "bad_cpuinfo"
    bad_cpuinfo.write_bytes(b"\xff\xfe\xfd")

    dt_dir = tmp_path / "dt"
    dt_dir.mkdir()
    (dt_dir / "model").write_bytes(b"\x00\x00")
    (dt_dir / "serial-number").write_bytes(b"\xff\xfe")

    monkeypatch.setattr("rpi_bad_power_ng.board.platform.release", lambda: "6.18.0")

    info = get_board_info(cpuinfo_path=bad_cpuinfo, devicetree_dir=dt_dir)
    assert info == BoardInfo(kernel_version="6.18.0")


def test_get_board_info_power_supply_and_bootloader_details(tmp_path: Path) -> None:
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("Revision\t: d04170\n", encoding="utf-8")

    dt_dir = tmp_path / "dt"
    power_dir = dt_dir / "chosen" / "power"
    power_dir.mkdir(parents=True)
    (power_dir / "max_current").write_bytes(struct.pack(">I", 5000))
    (power_dir / "usb_max_current_enable").write_bytes(struct.pack(">I", 1))
    (power_dir / "usb_over_current_detected").write_bytes(struct.pack(">I", 0))
    (power_dir / "sd_overcurrent").write_bytes(struct.pack(">I", 0))
    (power_dir / "power_reset").write_bytes(struct.pack(">I", 0))
    (power_dir / "rpi_power_supply").write_bytes(struct.pack(">II", 0x2E8A, 0xF0000))
    # 4 fixed PDOs (5V/5A, 9V/3A, 12V/2.25A, 15V/1.8A) + 1 non-fixed + 1 zero + tail
    pdo_bytes = (
        bytes.fromhex("0a0191f40002d12c0003c0e10004b0b4")
        + struct.pack(">II", 0xC0000000, 0)
        + b"\x00\x00"
    )
    (power_dir / "usbpd_power_data_objects").write_bytes(pdo_bytes)

    bl_dir = dt_dir / "chosen" / "bootloader"
    bl_dir.mkdir(parents=True)
    (bl_dir / "version").write_bytes(b"66f33f7e651cf482a26fb2c931a7587bb14e71db\x00")
    (bl_dir / "build-timestamp").write_bytes(struct.pack(">I", 1778498402))
    (bl_dir / "update-timestamp").write_bytes(struct.pack(">I", 1783090034))
    (bl_dir / "rsts").write_bytes(struct.pack(">I", 32))

    info = get_board_info(
        cpuinfo_path=cpuinfo,
        devicetree_dir=dt_dir,
        kernel_version="6.18.59-haos-raspi",
    )
    assert info.power_supply == PowerSupplyInfo(
        max_current_ma=5000,
        usb_max_current_enabled=True,
        usb_over_current_detected=False,
        sd_over_current_detected=False,
        power_reset=0,
        official_rpi_psu=True,
        usb_pd_pdos=(
            UsbPdPdo(voltage_mv=5000, max_current_ma=5000, raw=0x0A0191F4),
            UsbPdPdo(voltage_mv=9000, max_current_ma=3000, raw=0x0002D12C),
            UsbPdPdo(voltage_mv=12000, max_current_ma=2250, raw=0x0003C0E1),
            UsbPdPdo(voltage_mv=15000, max_current_ma=1800, raw=0x0004B0B4),
        ),
    )
    assert [pdo.label for pdo in info.power_supply.usb_pd_pdos] == [
        "5V/5A",
        "9V/3A",
        "12V/2.25A",
        "15V/1.8A",
    ]
    assert info.bootloader == BootloaderInfo(
        version="66f33f7e651cf482a26fb2c931a7587bb14e71db",
        build_timestamp=1778498402,
        update_timestamp=1783090034,
        reset_status=32,
    )

    # Third-party PSU, zero-length/zero-value edge cases
    (power_dir / "rpi_power_supply").write_bytes(struct.pack(">I", 0x1234))
    assert (
        get_board_info(
            cpuinfo_path=cpuinfo, devicetree_dir=dt_dir
        ).power_supply.official_rpi_psu  # type: ignore[union-attr]
        is False
    )
    (power_dir / "rpi_power_supply").write_bytes(struct.pack(">I", 0))
    assert (
        get_board_info(
            cpuinfo_path=cpuinfo, devicetree_dir=dt_dir
        ).power_supply.official_rpi_psu  # type: ignore[union-attr]
        is None
    )
    (power_dir / "rpi_power_supply").write_bytes(b"\x01\x02")
    assert (
        get_board_info(
            cpuinfo_path=cpuinfo, devicetree_dir=dt_dir
        ).power_supply.official_rpi_psu  # type: ignore[union-attr]
        is None
    )
    # Zero voltage/current fixed PDO is skipped
    (power_dir / "usbpd_power_data_objects").write_bytes(struct.pack(">I", 0x00000001))
    assert (
        get_board_info(
            cpuinfo_path=cpuinfo, devicetree_dir=dt_dir
        ).power_supply.usb_pd_pdos  # type: ignore[union-attr]
        == ()
    )
