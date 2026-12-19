# Changelog

All notable changes to `rpi-bad-power-ng` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.0] - 2026-12-19

### Added
- **Pure-Python `/dev/vcio` VideoCore mailbox client (`rpi_bad_power_ng.vcio`):**
  - Zero-dependency `run_vcio_gencmd()` executing read-only firmware commands via Linux `ioctl` (`0xC0086400` on 64-bit, `0xC0046400` on 32-bit, tag `0x00030080`) without `vcgencmd`. Gracefully returns `None` when `/dev/vcio` is absent, unreadable, or returns a firmware error.
  - `parse_pmic_read_adc()`, `get_pmic_metrics()`, `PmicRail`, and `PmicMetrics` exposing Raspberry Pi 5 `EXT5V_V`, `VDD_CORE_V`, `VDD_CORE_A`, `BATT_V`, computed `total_power_w`, and per-rail measurements.
  - `get_vcio_throttled_status()` and automatic `/dev/vcio` fallback in `get_throttled_status()` when legacy `soc:firmware/get_throttled` sysfs is absent (unlocking `get_throttled` decoding on Raspberry Pi 5 / Linux 6.x).
- **Extended Raspberry Pi 5 Device Tree power & bootloader decoding (`board.py`):**
  - `UsbPdPdo`, `PowerSupplyInfo` (`max_current_ma`, `usb_max_current_enabled`, `usb_over_current_detected`, `sd_over_current_detected`, `power_reset`, `official_rpi_psu`, `usb_pd_pdos`), and `BootloaderInfo` (`version`, `build_timestamp`, `update_timestamp`, `reset_status`).
- **Extended NVMe, thermal trip points, RTC battery & optional PMIC telemetry (`hardware.py`):**
  - `ThermalTripPoint` (`cpu_trip_points`), `RtcBatteryStatus` (`rtc_battery`), extended `NvmeThermalStatus` (`sensor_temperatures_c`, `model`, `firmware_rev`, `state`, PCIe link speed/width), and `include_pmic=True` option in `get_hardware_metrics()`.
- **Full `rpi_bad_power` compatibility shim exports** for all new `vcio`, `board`, and `hardware` symbols.

## [0.4.0] - 2026-12-11

### Added
- **Non-colliding `rpi_bad_power_ng` namespace:** Canonical implementation now lives in `rpi_bad_power_ng`, with `rpi_bad_power` preserved as a 100% drop-in compatibility shim so Marketplace/HACS integrations can co-exist safely alongside Home Assistant Core's built-in `rpi_power` (`rpi-bad-power==0.1.0`).
- **Pi 5 USB-PD negotiated max current (`BoardInfo.psu_max_current_ma`):** Reads `/sys/firmware/devicetree/base/chosen/power/max_current` (big-endian `u32`, e.g., `5000` mA vs `3000` mA).
- **PoE / PoE+ HAT fan & `cpuinfo_cur_freq` fallback:** Added `rpi_poe_fan` / `rpi-poe-fan` support in `get_hardware_metrics()` and `cpuinfo_cur_freq` fallback when `scaling_cur_freq` is unavailable.
- **Keyword-only discovery overrides:** `get_rpi_volt_hwmon()` and `new_under_voltage(*, hwmon_dir=None, legacy_path=None)` accept optional path overrides.

### Fixed
- **`AsyncUnderVoltageWatcher` async shutdown & exhaustion handling:**
  - `aclose()` / `__aexit__()` now offload `thread.join()` via `asyncio.to_thread()` so stalled sysfs reads never block the asyncio event loop.
  - `_start()` cleans up `wake_r`/`wake_w` pipe file descriptors if initialization raises before `thread.start()`.
  - `__anext__()` tracks exhaustion (`_exhausted`) so repeated `anext()` calls after completion raise `StopAsyncIteration` immediately instead of blocking.
- **Single-pass `/sys/class/hwmon` scan:** `get_hardware_metrics()` now indexes `/sys/class/hwmon` once per call instead of scanning 4× separately, and `find_hwmon_by_name()` uses a late-bound `None` sentinel for `SYSFILE_HWMON_DIR`.

## [0.3.0] - 2026-12-02

### Added
- **Board identity & revision decoding (`rpi_bad_power.board`)**:
  - `BoardInfo`, `decode_revision()`, and `get_board_info()` reading `/proc/cpuinfo` (with `/sys/firmware/devicetree/base/` fallback) and `platform.release()` to expose `model`, `revision`, `serial_number`, `kernel_version`, plus decoded `memory_mb`, `manufacturer`, `processor`, and `pcb_revision`.
- **Read-only Linux sysfs hardware & thermal telemetry (`rpi_bad_power.hardware`)**:
  - `HardwareMetrics`, `FanStatus`, `CpuFrequencyStatus`, `NvmeThermalStatus`, `find_hwmon_by_name()`, and `get_hardware_metrics()` reading SoC/CPU temperature (`cpu_thermal` / `thermal_zone*`), Raspberry Pi 5 RP1 temperature (`rp1_adc`), active cooler PWM fan speed/duty/cooling state (`pwmfan` + `cooling_device*`), CPU scaling frequency & governor (`cpufreq/policy0`), and NVMe composite temperature/thresholds (`nvme`), all purely via read-only Linux sysfs with zero runtime dependencies and full HAOS/Docker container compatibility.

## [0.2.0] - 2026-11-21

### Added
- **Event-driven kernel push watcher (`rpi_bad_power.watcher.AsyncUnderVoltageWatcher`)**:
  - `UnderVoltage.supports_push` property (`True` for `UnderVoltageNew` on Linux with `POLLPRI`, `False` for `UnderVoltageLegacy`).
  - `UnderVoltageNew.async_watch(emit_initial=True)` async iterator & context manager monitoring `/sys/class/hwmon/hwmon*/in0_lcrit_alarm` via Linux `select.poll()` (`POLLPRI | POLLERR`) with a self-pipe wakeup channel for instant cancellation and zero file descriptor leaks.
- **Full `get_throttled` bitmask telemetry (`rpi_bad_power.throttled`)**:
  - `ThrottledFlag`, `ThrottledStatus` (decoding active bits 0–3 and sticky bits 16–19), `get_throttled_status()`, and `UnderVoltageLegacy.get_throttled_status()`.
- **Structured exception (`RpiBadPowerError`)**:
  - Subclasses `OSError` (preserving `errno` and `filename` on I/O errors) for full backwards compatibility with `except OSError:` handlers.
- **PEP 561 type marker (`rpi_bad_power/py.typed`)** and full strict typing (`mypy --strict`).
- **Path introspection properties**: `UnderVoltageNew.alarm_path` and `UnderVoltageLegacy.throttled_path`.

### Fixed
- Replaced fragile `file.read()[:-1]` slicing with `.strip()` so sysfs files lacking a trailing newline or using `\r\n` are parsed reliably.
- Hardened `get_rpi_volt_hwmon()` and `new_under_voltage()` to handle `OSError` / `PermissionError` / corrupt UTF-8 entries across sibling `hwmon*` devices and verify `in0_lcrit_alarm` / `get_throttled` readability before returning an instance.
- Rejected empty, malformed, or negative values in both `UnderVoltageNew.get()` and `UnderVoltageLegacy.get()` with `RpiBadPowerError`.
- Made `UnderVoltage` a proper `abc.ABC` with `@abstractmethod` on `get()`.
- Precomputed `self._alarm_path` in `UnderVoltageNew.__init__` and explicitly specified `encoding="utf-8"` on all file opens.

### Changed
- Migrated packaging from legacy `setup.py` / `setup.cfg` to PEP 621 `pyproject.toml` with `hatchling` and `uv` (`requires-python = ">=3.12"`), published as `rpi-bad-power-ng` while preserving the `rpi_bad_power` import package.
- Replaced legacy custom `open()` mocks in `test_rpi_bad_power.py` with `pytest` `tmp_path` + `monkeypatch` test suites under `tests/` achieving >97% branch coverage.
- Removed broken upstream Gitee mirror workflow and modernized GitHub Actions (`ci.yml`, `publish.yml` via PyPI Trusted Publishing with attestations, and `codeql-analysis.yml` v4).

## [0.1.0] - 2020-11-16

- Initial upstream release (`shenxn/rpi-bad-power` commit `41800a3`) supporting modern `raspberrypi-hwmon` (`in0_lcrit_alarm`) and legacy `get_throttled` sysfs under-voltage detection.
