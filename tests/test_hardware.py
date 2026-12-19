"""Tests for read-only Raspberry Pi Linux sysfs hardware telemetry."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import rpi_bad_power_ng
from rpi_bad_power_ng import (
    CpuFrequencyStatus,
    FanStatus,
    HardwareMetrics,
    NvmeThermalStatus,
    PmicMetrics,
    RtcBatteryStatus,
    ThermalTripPoint,
    find_hwmon_by_name,
    get_hardware_metrics,
)

if TYPE_CHECKING:
    import pytest


def _write_hwmon(root: Path, idx: int, name: str, files: dict[str, str]) -> Path:
    hwmon = root / f"hwmon{idx}"
    hwmon.mkdir(parents=True)
    (hwmon / "name").write_text(f"{name}\n", encoding="utf-8")
    for filename, content in files.items():
        (hwmon / filename).write_text(content, encoding="utf-8")
    return hwmon


def test_get_hardware_metrics_full_rpi5_layout(tmp_path: Path) -> None:
    hwmon_dir = tmp_path / "hwmon"
    thermal_dir = tmp_path / "thermal"
    cpufreq_dir = tmp_path / "cpufreq"
    thermal_dir.mkdir()
    cpufreq_dir.mkdir()

    _write_hwmon(hwmon_dir, 0, "cpu_thermal", {"temp1_input": "48500\n"})
    _write_hwmon(
        hwmon_dir,
        1,
        "nvme",
        {
            "temp1_input": "39850\n",
            "temp1_max": "89850\n",
            "temp1_crit": "94850\n",
            "temp1_alarm": "0\n",
        },
    )
    _write_hwmon(hwmon_dir, 2, "rp1_adc", {"temp1_input": "58958\n"})
    _write_hwmon(hwmon_dir, 3, "pwmfan", {"fan1_input": "3509\n", "pwm1": "75\n"})
    _write_hwmon(hwmon_dir, 4, "rpi_volt", {"in0_lcrit_alarm": "0\n"})

    cooling = thermal_dir / "cooling_device0"
    cooling.mkdir()
    (cooling / "type").write_text("pwm-fan\n", encoding="utf-8")
    (cooling / "cur_state").write_text("1\n", encoding="utf-8")
    (cooling / "max_state").write_text("4\n", encoding="utf-8")

    (cpufreq_dir / "scaling_cur_freq").write_text("1900000\n", encoding="utf-8")
    (cpufreq_dir / "scaling_min_freq").write_text("1500000\n", encoding="utf-8")
    (cpufreq_dir / "scaling_max_freq").write_text("2400000\n", encoding="utf-8")
    (cpufreq_dir / "scaling_governor").write_text("ondemand\n", encoding="utf-8")

    metrics = get_hardware_metrics(
        hwmon_dir=hwmon_dir,
        thermal_dir=thermal_dir,
        cpufreq_dir=cpufreq_dir,
        rtc_dir=tmp_path / "missing_rtc",
        nvme_dir=tmp_path / "missing_nvme",
    )

    assert metrics == HardwareMetrics(
        cpu_temperature_c=48.5,
        rp1_temperature_c=58.96,
        fan=FanStatus(
            rpm=3509,
            pwm=75,
            pwm_percent=29.4,
            cooling_state=1,
            cooling_max_state=4,
        ),
        cpu_frequency=CpuFrequencyStatus(
            current_mhz=1900.0,
            min_mhz=1500.0,
            max_mhz=2400.0,
            governor="ondemand",
        ),
        nvme=NvmeThermalStatus(
            temperature_c=39.85,
            max_c=89.85,
            crit_c=94.85,
            alarm=False,
        ),
    )


def test_get_hardware_metrics_thermal_zone_fallback_and_missing_devices(
    tmp_path: Path,
) -> None:
    hwmon_dir = tmp_path / "hwmon"
    hwmon_dir.mkdir()
    # Entry with no name file and entry with invalid UTF-8 name
    (hwmon_dir / "hwmon0").mkdir()
    bad_hwmon = hwmon_dir / "hwmon1"
    bad_hwmon.mkdir()
    (bad_hwmon / "name").write_bytes(b"\xff\xfe")
    # cpu_thermal present but missing temp1_input -> falls back to thermal_zone
    _write_hwmon(hwmon_dir, 2, "cpu_thermal", {})
    # nvme present with invalid values -> returns None
    _write_hwmon(
        hwmon_dir,
        3,
        "nvme",
        {"temp1_input": "not-a-number\n", "temp1_alarm": "2\n"},
    )
    # pwmfan present with out-of-range pwm -> pwm_percent stays None
    _write_hwmon(hwmon_dir, 4, "pwmfan", {"fan1_input": "1200\n", "pwm1": "300\n"})

    thermal_dir = tmp_path / "thermal"
    other_zone = thermal_dir / "thermal_zone0"
    other_zone.mkdir(parents=True)
    (other_zone / "type").write_text("acpitz\n", encoding="utf-8")
    (other_zone / "temp").write_text("25000\n", encoding="utf-8")

    cpu_zone_empty = thermal_dir / "thermal_zone1"
    cpu_zone_empty.mkdir()
    (cpu_zone_empty / "type").write_text("cpu-thermal\n", encoding="utf-8")

    cpu_zone = thermal_dir / "thermal_zone2"
    cpu_zone.mkdir()
    (cpu_zone / "type").write_text("cpu-thermal\n", encoding="utf-8")
    (cpu_zone / "temp").write_text("51250\n", encoding="utf-8")

    other_cooling = thermal_dir / "cooling_device0"
    other_cooling.mkdir()
    (other_cooling / "type").write_text("Processor\n", encoding="utf-8")

    metrics = get_hardware_metrics(
        hwmon_dir=hwmon_dir,
        thermal_dir=thermal_dir,
        cpufreq_dir=tmp_path / "no_cpufreq",
        rtc_dir=tmp_path / "missing_rtc",
        nvme_dir=tmp_path / "missing_nvme",
    )

    assert metrics.cpu_temperature_c == 51.25
    assert metrics.rp1_temperature_c is None
    assert metrics.fan == FanStatus(
        rpm=1200,
        pwm=300,
        pwm_percent=None,
        cooling_state=None,
        cooling_max_state=None,
    )
    assert metrics.cpu_frequency is None
    assert metrics.nvme is None


def test_get_hardware_metrics_completely_empty_system(tmp_path: Path) -> None:
    metrics = get_hardware_metrics(
        hwmon_dir=tmp_path / "missing_hwmon",
        thermal_dir=tmp_path / "missing_thermal",
        cpufreq_dir=tmp_path / "missing_cpufreq",
        rtc_dir=tmp_path / "missing_rtc",
        nvme_dir=tmp_path / "missing_nvme",
    )
    assert metrics == HardwareMetrics()


def test_find_hwmon_and_thermal_permission_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert find_hwmon_by_name("cpu_thermal", tmp_path / "does_not_exist") is None

    thermal_dir = tmp_path / "thermal"
    thermal_dir.mkdir()

    def _raise_oserror(self: Path, pattern: str) -> object:
        raise PermissionError(f"denied: {self}/{pattern}")

    monkeypatch.setattr("pathlib.Path.glob", _raise_oserror)
    metrics = get_hardware_metrics(
        hwmon_dir=tmp_path / "missing_hwmon",
        thermal_dir=thermal_dir,
        cpufreq_dir=tmp_path / "missing_cpufreq",
        rtc_dir=tmp_path / "missing_rtc",
        nvme_dir=tmp_path / "missing_nvme",
    )
    assert metrics == HardwareMetrics()


def test_nvme_alarm_true_and_empty_sysfs_file(tmp_path: Path) -> None:
    hwmon_dir = tmp_path / "hwmon"
    _write_hwmon(
        hwmon_dir,
        0,
        "nvme",
        {"temp1_input": "95100\n", "temp1_alarm": "1\n"},
    )
    cpufreq_dir = tmp_path / "cpufreq"
    cpufreq_dir.mkdir()
    (cpufreq_dir / "scaling_governor").write_text("   \n", encoding="utf-8")

    metrics = get_hardware_metrics(
        hwmon_dir=hwmon_dir,
        thermal_dir=tmp_path / "missing_thermal",
        cpufreq_dir=cpufreq_dir,
        rtc_dir=tmp_path / "missing_rtc",
        nvme_dir=tmp_path / "missing_nvme",
    )
    assert metrics.nvme == NvmeThermalStatus(
        temperature_c=95.1,
        max_c=None,
        crit_c=None,
        alarm=True,
    )
    assert metrics.cpu_frequency is None


def test_hardware_metrics_default_paths_do_not_raise() -> None:
    # Smoke-test default system paths on whatever Linux host runs pytest
    metrics = get_hardware_metrics()
    assert isinstance(metrics, HardwareMetrics)
    assert os.fspath("/sys/class/hwmon") == "/sys/class/hwmon"


def test_hardware_metrics_single_pass_hwmon_scan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hwmon_dir = tmp_path / "hwmon"
    _write_hwmon(hwmon_dir, 0, "cpu_thermal", {"temp1_input": "45000\n"})
    _write_hwmon(hwmon_dir, 1, "rp1_adc", {"temp1_input": "55000\n"})
    _write_hwmon(hwmon_dir, 2, "pwmfan", {"fan1_input": "2000\n", "pwm1": "51\n"})
    _write_hwmon(hwmon_dir, 3, "nvme", {"temp1_input": "38000\n"})

    orig_iterdir = Path.iterdir
    iterdir_calls = 0

    def _counting_iterdir(self: Path) -> object:
        nonlocal iterdir_calls
        if self == hwmon_dir:
            iterdir_calls += 1
        return orig_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", _counting_iterdir)

    metrics = get_hardware_metrics(
        hwmon_dir=hwmon_dir,
        thermal_dir=tmp_path / "no_thermal",
        cpufreq_dir=tmp_path / "no_cpufreq",
    )
    assert iterdir_calls == 1
    assert metrics.cpu_temperature_c == 45.0
    assert metrics.rp1_temperature_c == 55.0
    assert metrics.fan is not None
    assert metrics.fan.rpm == 2000
    assert metrics.nvme is not None
    assert metrics.nvme.temperature_c == 38.0


def test_find_hwmon_by_name_late_bound_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hwmon_dir = tmp_path / "hwmon"
    expected = _write_hwmon(hwmon_dir, 0, "cpu_thermal", {"temp1_input": "42000\n"})
    monkeypatch.setattr(rpi_bad_power_ng.hardware, "SYSFILE_HWMON_DIR", str(hwmon_dir))

    assert find_hwmon_by_name("cpu_thermal") == expected


def test_poe_hat_fan_and_cpuinfo_cur_freq_fallback(tmp_path: Path) -> None:
    hwmon_dir = tmp_path / "hwmon"
    _write_hwmon(hwmon_dir, 0, "rpi_poe_fan", {"pwm1": "128\n"})

    thermal_dir = tmp_path / "thermal"
    cooling = thermal_dir / "cooling_device0"
    cooling.mkdir(parents=True)
    (cooling / "type").write_text("rpi-poe-fan\n", encoding="utf-8")
    (cooling / "cur_state").write_text("2\n", encoding="utf-8")
    (cooling / "max_state").write_text("4\n", encoding="utf-8")

    cpufreq_dir = tmp_path / "cpufreq"
    cpufreq_dir.mkdir()
    (cpufreq_dir / "cpuinfo_cur_freq").write_text("1500000\n", encoding="utf-8")

    metrics = get_hardware_metrics(
        hwmon_dir=hwmon_dir,
        thermal_dir=thermal_dir,
        cpufreq_dir=cpufreq_dir,
        rtc_dir=tmp_path / "missing_rtc",
        nvme_dir=tmp_path / "missing_nvme",
    )
    assert metrics.fan == FanStatus(
        rpm=None,
        pwm=128,
        pwm_percent=50.2,
        cooling_state=2,
        cooling_max_state=4,
    )
    assert metrics.cpu_frequency == CpuFrequencyStatus(
        current_mhz=1500.0,
        min_mhz=None,
        max_mhz=None,
        governor=None,
    )


def test_extended_nvme_trip_points_rtc_and_pmic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hwmon_dir = tmp_path / "hwmon"
    _write_hwmon(
        hwmon_dir,
        0,
        "nvme",
        {
            "temp1_input": "40000\n",
            "temp1_max": "89850\n",
            "temp1_crit": "94850\n",
            "temp1_alarm": "0\n",
            "temp2_input": "39500\n",
            "temp3_input": "41250\n",
        },
    )

    nvme_dir = tmp_path / "nvme0"
    (nvme_dir / "device").mkdir(parents=True)
    (nvme_dir / "model").write_text("FIKWOT FN501 Pro 512GB  \n", encoding="utf-8")
    (nvme_dir / "firmware_rev").write_text("SN12517\n", encoding="utf-8")
    (nvme_dir / "state").write_text("live\n", encoding="utf-8")
    (nvme_dir / "device" / "current_link_speed").write_text(
        "5.0 GT/s PCIe\n", encoding="utf-8"
    )
    (nvme_dir / "device" / "current_link_width").write_text("1\n", encoding="utf-8")
    (nvme_dir / "device" / "max_link_speed").write_text(
        "8.0 GT/s PCIe\n", encoding="utf-8"
    )
    (nvme_dir / "device" / "max_link_width").write_text("4\n", encoding="utf-8")

    thermal_dir = tmp_path / "thermal"
    zone = thermal_dir / "thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "type").write_text("cpu-thermal\n", encoding="utf-8")
    (zone / "temp").write_text("49000\n", encoding="utf-8")
    (zone / "trip_point_0_type").write_text("critical\n", encoding="utf-8")
    (zone / "trip_point_0_temp").write_text("110000\n", encoding="utf-8")
    (zone / "trip_point_0_hyst").write_text("0\n", encoding="utf-8")
    (zone / "trip_point_1_type").write_text("active\n", encoding="utf-8")
    (zone / "trip_point_1_temp").write_text("50000\n", encoding="utf-8")
    (zone / "trip_point_1_hyst").write_text("5000\n", encoding="utf-8")
    # Missing type -> skipped
    (zone / "trip_point_2_temp").write_text("60000\n", encoding="utf-8")

    rtc_dir = tmp_path / "rtc0"
    rtc_dir.mkdir()
    (rtc_dir / "battery_voltage").write_text("3050000\n", encoding="utf-8")
    (rtc_dir / "charging_voltage").write_text("3100000\n", encoding="utf-8")
    (rtc_dir / "charging_voltage_min").write_text("1300000\n", encoding="utf-8")
    (rtc_dir / "charging_voltage_max").write_text("4400000\n", encoding="utf-8")

    fake_pmic = PmicMetrics(ext5v_v=5.104, total_power_w=2.613)
    monkeypatch.setattr(
        rpi_bad_power_ng.hardware,
        "get_pmic_metrics",
        lambda *, device_path=None: (
            fake_pmic if device_path == "/dev/vcio-test" else None
        ),
    )

    metrics = get_hardware_metrics(
        hwmon_dir=hwmon_dir,
        thermal_dir=thermal_dir,
        cpufreq_dir=tmp_path / "missing_cpufreq",
        rtc_dir=rtc_dir,
        nvme_dir=nvme_dir,
        include_pmic=True,
        vcio_device_path="/dev/vcio-test",
    )

    assert metrics.nvme == NvmeThermalStatus(
        temperature_c=40.0,
        max_c=89.85,
        crit_c=94.85,
        alarm=False,
        sensor_temperatures_c=(39.5, 41.25),
        model="FIKWOT FN501 Pro 512GB",
        firmware_rev="SN12517",
        state="live",
        pcie_link_speed="5.0 GT/s PCIe",
        pcie_link_width=1,
        pcie_max_link_speed="8.0 GT/s PCIe",
        pcie_max_link_width=4,
    )
    assert metrics.cpu_trip_points == (
        ThermalTripPoint(trip_type="critical", temp_c=110.0, hysteresis_c=0.0),
        ThermalTripPoint(trip_type="active", temp_c=50.0, hysteresis_c=5.0),
    )
    assert metrics.rtc_battery == RtcBatteryStatus(
        battery_voltage_v=3.05,
        charging_voltage_v=3.1,
        charging_voltage_min_v=1.3,
        charging_voltage_max_v=4.4,
    )
    assert metrics.pmic == fake_pmic


def test_glob_errors_in_trip_points_and_nvme_sensor_temps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hwmon_dir = tmp_path / "hwmon"
    _write_hwmon(hwmon_dir, 0, "nvme", {"temp1_input": "40000\n"})
    thermal_dir = tmp_path / "thermal"
    zone = thermal_dir / "thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "type").write_text("cpu-thermal\n", encoding="utf-8")

    orig_glob = Path.glob

    def _selective_glob(self: Path, pattern: str) -> object:
        if pattern in ("trip_point_*_temp", "temp*_input"):
            raise PermissionError(f"denied: {pattern}")
        return orig_glob(self, pattern)

    monkeypatch.setattr(Path, "glob", _selective_glob)
    metrics = get_hardware_metrics(
        hwmon_dir=hwmon_dir,
        thermal_dir=thermal_dir,
        cpufreq_dir=tmp_path / "missing_cpufreq",
        rtc_dir=tmp_path / "missing_rtc",
        nvme_dir=tmp_path / "missing_nvme",
    )
    assert metrics.cpu_trip_points == ()
    assert metrics.nvme is not None
    assert metrics.nvme.sensor_temperatures_c == ()
