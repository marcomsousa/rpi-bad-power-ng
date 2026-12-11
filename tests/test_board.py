"""Tests for Raspberry Pi board identity and revision decoding."""

from __future__ import annotations

import struct
from typing import TYPE_CHECKING

import pytest

from rpi_bad_power_ng import BoardInfo, decode_revision, get_board_info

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
