# `rpi-bad-power-ng` — Agent & Engineering Guide (`AGENTS.md`)

## 1. Repository Overview & Provenance

`marcomsousa/rpi-bad-power-ng` is a **100% independent mirror and next-generation continuation** of [`shenxn/rpi-bad-power`](https://github.com/shenxn/rpi-bad-power) (mirrored from `master` at commit `41800a3`, tag `v0.1.0`).

- **License:** MIT License — preserve the original copyright notice in [`LICENSE`](LICENSE) and credit `@shenxn` and `@swetoast` when evolving the project.
- **Primary Goal:** Maintain a rock-solid, modern, zero-dependency Python library for Raspberry Pi under-voltage and power-health detection that remains **100% drop-in compatible** with Home Assistant Core's built-in [`rpi_power`](https://www.home-assistant.io/integrations/rpi_power/) integration ([`homeassistant/components/rpi_power`](https://github.com/home-assistant/core/tree/dev/homeassistant/components/rpi_power)).
- **Current Version (`0.5.0`):** Phases 1–4 are complete, including the dual-namespace architecture (`rpi_bad_power_ng` canonical package + `rpi_bad_power` drop-in shim), non-blocking `AsyncUnderVoltageWatcher.aclose()`, single-pass `hwmon` discovery, PoE HAT fan support, pure-Python `/dev/vcio` VideoCore mailbox client (`pmic_read_adc` + `get_throttled` fallback on modern kernels), Pi 5 Device Tree USB-PD/over-current/bootloader decoding, RTC backup battery sysfs, NVMe controller/PCIe metadata, and CPU thermal trip points. Tested across Python 3.12–3.15. Companion Marketplace integration [`marcomsousa/rpi-bad-power-ng-marketplace`](https://github.com/marcomsousa/rpi-bad-power-ng-marketplace) is officially merged into `hacs/default` ([PR #15486](https://github.com/hacs/default/pull/15486), merged 2026-12-17) and available directly in the Home Assistant Marketplace default catalog.

---

## 2. Repository Architecture Map

```text
rpi-bad-power-ng/
├── rpi_bad_power_ng/     # Canonical non-colliding package (used by rpi_power_ng Marketplace)
│   ├── __init__.py       # Public API, constants, hwmon discovery, UnderVoltage classes
│   ├── _sysfs.py         # Internal sysfs readability checks and alarm value parser
│   ├── board.py          # BoardInfo (incl. psu_max_current_ma), decode_revision(), get_board_info()
│   ├── exceptions.py     # RpiBadPowerError (subclass of OSError preserving errno/filename)
│   ├── hardware.py       # Single-pass hwmon discovery, HardwareMetrics, FanStatus, CpuFrequencyStatus, NvmeThermalStatus
│   ├── throttled.py      # ThrottledFlag, ThrottledStatus, read_throttled_status()
│   ├── watcher.py        # AsyncUnderVoltageWatcher (Linux POLLPRI|POLLERR + to_thread join)
│   └── py.typed          # PEP 561 typed package marker
├── rpi_bad_power/        # Thin 100% drop-in compatibility shim re-exporting rpi_bad_power_ng
│   ├── __init__.py       # Preserves HA Core imports & monkeypatchable SYSFILE_* globals
│   ├── _sysfs.py / board.py / exceptions.py / hardware.py / throttled.py / watcher.py
│   └── py.typed
├── tests/
│   ├── __init__.py
│   ├── test_board.py          # /proc/cpuinfo, Device Tree fallback, psu_max_current_ma & revision decoding tests
│   ├── test_ha_compat.py      # Home Assistant Core rpi_power drop-in contract & version parity tests
│   ├── test_hardware.py       # Full Pi 5 & PoE HAT hwmon/thermal/cpufreq/nvme sysfs tests
│   ├── test_rpi_bad_power.py  # Discovery, parsing, newline/whitespace, permission & I/O error tests
│   ├── test_throttled.py      # Bitmask flag decoding and get_throttled_status() tests
│   └── test_watcher.py        # Async POLLPRI watcher, deduplication, cancellation & fd-leak tests
├── .github/workflows/
│   ├── ci.yml                 # Matrix CI (Python 3.12–3.15): ruff, mypy --strict, pytest, uv build
│   ├── publish.yml            # Release-gated PyPI Trusted Publishing (OIDC + attestations)
│   └── codeql-analysis.yml    # CodeQL v4 Python security analysis
├── pyproject.toml        # PEP 621 metadata (hatchling), ruff, mypy --strict, pytest, coverage
├── uv.lock               # Reproducible lockfile for dev dependencies
├── CHANGELOG.md          # Release history
├── README.md             # User documentation & examples
└── AGENTS.md             # This guide
```

---

## 3. Strict Home Assistant Compatibility Contract (DO NOT BREAK)

Home Assistant Core's [`rpi_power`](https://www.home-assistant.io/integrations/rpi_power/) integration imports and uses this library across [`__init__.py`](https://github.com/home-assistant/core/blob/dev/homeassistant/components/rpi_power/__init__.py), [`binary_sensor.py`](https://github.com/home-assistant/core/blob/dev/homeassistant/components/rpi_power/binary_sensor.py), [`config_flow.py`](https://github.com/home-assistant/core/blob/dev/homeassistant/components/rpi_power/config_flow.py), and [`manifest.json`](https://github.com/home-assistant/core/blob/dev/homeassistant/components/rpi_power/manifest.json) (with tests in [`tests/components/rpi_power`](https://github.com/home-assistant/core/tree/dev/tests/components/rpi_power)).

> [!IMPORTANT]
> **Always inspect live upstream Home Assistant Core `rpi_power` before and after library changes** (`gh api repos/home-assistant/core/contents/homeassistant/components/rpi_power`) to verify exact compatibility with imports, typing (`ConfigEntry[UnderVoltage]`), executor-thread behavior, repair flows, and loggers.

Every release **must preserve full backwards compatibility** with the contract below:

### 3.1 Package & Import Name
- The PyPI distribution name is **`rpi-bad-power-ng`**, shipping **`rpi_bad_power_ng`** (canonical non-colliding namespace) and **`rpi_bad_power`** (100% drop-in compatibility shim for HA Core's `rpi_power`).
- Logger namespace must remain `rpi_bad_power` (`manifest.json` declares `"loggers": ["rpi_bad_power"]`).

### 3.2 Public API Used Directly by Home Assistant Core
```python
from rpi_bad_power import UnderVoltage, new_under_voltage
```
- `new_under_voltage() -> UnderVoltage | None`
  - Synchronous function (called via `await hass.async_add_executor_job(new_under_voltage)`).
  - **Must return `None`** on non-Raspberry Pi hardware or unsupported kernels/containers (never raise on unsupported platforms — HA relies on `None` to abort `config_flow` with `no_devices_found` and raise `ConfigEntryError` during `async_setup_entry`).
- `UnderVoltage.get() -> bool`
  - Synchronous method returning `True` if under-voltage is currently detected, `False` if power is normal.
  - Raises `RpiBadPowerError` (a subclass of `OSError`) on transient I/O or malformed sysfs reads.
  - Must remain thread-safe and safe to run inside Home Assistant's executor thread pool.

### 3.3 Legacy Public Symbols (Preserve at Top-Level `rpi_bad_power`)
- `HWMON_NAME`, `SYSFILE_HWMON_DIR`, `SYSFILE_HWMON_FILE`, `SYSFILE_LEGACY`, `UNDERVOLTAGE_STICKY_BIT`
- `get_rpi_volt_hwmon`
- `UnderVoltage`, `UnderVoltageNew`, `UnderVoltageLegacy`, `new_under_voltage`

### 3.4 Runtime & Environment Constraints
- **Zero third-party runtime dependencies:** Python standard library only.
- **Supported Python versions:** Python `>=3.12` (tested on 3.12, 3.13, 3.14, 3.15).
- **Container & HAOS compatibility:** Must operate purely via standard Linux sysfs files mounted read-only inside Home Assistant OS / Docker containers without requiring `vcgencmd`, `sudo`, or root privileges.

---

## 4. Linux Kernel & Hardware Context

1. **Modern Interface (`raspberrypi-hwmon`, Linux 4.19+ through Raspberry Pi 5):**
   - Driver: `drivers/hwmon/raspberrypi-hwmon.c`.
   - Exposes `/sys/class/hwmon/hwmon*/name` containing `"rpi_volt"` and sibling file `in0_lcrit_alarm` (`"0"` = normal, `"1"` = under-voltage alarm).
   - **Critical kernel behavior:** The driver polls the VideoCore firmware mailbox every **2 seconds** (`POLL_PERIOD = HZ * 2`), reads and clears `UNDERVOLTAGE_STICKY_BIT` (`BIT(16)`), updates `in0_lcrit_alarm`, and triggers **`sysfs_notify()`** on state changes.
   - **Push notifications:** `AsyncUnderVoltageWatcher` monitors `in0_lcrit_alarm` with `select.poll()` (`POLLPRI | POLLERR`) in a dedicated daemon thread with a self-pipe wakeup channel — avoiding both Home Assistant's 30-second polling blind spot and executor thread-pool exhaustion.
2. **Legacy Interface (Linux 4.14–4.19):**
   - Path: `/sys/devices/platform/soc/soc:firmware/get_throttled`.
   - Exposes a hexadecimal bitmask decoded by `ThrottledStatus` (active bits 0–3, sticky bits 16–19; `BIT(16)` = `0x10000` is `UNDERVOLTAGE_STICKY_BIT`).

---

## 5. Remaining Future Roadmap

### Completed (`v0.2.0`–`v0.4.0`)
- [x] **Phase 1 — Core Bug Fixes & Hardening:** `.strip()` parsing, resilient hwmon discovery, readability verification, `RpiBadPowerError(OSError)`, `UnderVoltage(ABC)`, precomputed `Path`, explicit UTF-8.
- [x] **Phase 2 — Repository, CI/CD, Packaging & Test Modernization:** `uv` + `hatchling` PEP 621 `pyproject.toml`, `py.typed`, `ruff`, `mypy --strict`, `tests/` with `tmp_path`/`monkeypatch` (>97% branch coverage), GitHub Actions `ci.yml` / `publish.yml` / `codeql-analysis.yml`, removed broken `mirror.yml`.
- [x] **Phase 3 — Event-Driven Push Notifications (`sysfs_notify`):** `supports_push` and `AsyncUnderVoltageWatcher` via `UnderVoltageNew.async_watch()`, non-blocking `aclose()`, FD-safe `_start()`, and exhausted-iterator guard.
- [x] **Phase 4 (Core & Sysfs Telemetry) — Extended `get_throttled`, Board & Hardware Telemetry (`v0.3.0`–`v0.4.0`):** `ThrottledFlag`, `ThrottledStatus`, `BoardInfo` (including Pi 5 USB-PD `psu_max_current_ma`), single-pass `HardwareMetrics` (including PoE HAT fan & `cpuinfo_cur_freq` fallback), and dual `rpi_bad_power_ng` / `rpi_bad_power` namespace.
- [x] **Marketplace Companion Integration (`marcomsousa/rpi-bad-power-ng-marketplace`):** Dedicated `rpi_power_ng` integration with `local_push`, coordinators, diagnostics, repairs, translations, and brand assets — merged into `hacs/default` ([PR #15486](https://github.com/hacs/default/pull/15486)) and live in the default catalog.

### Remaining Future Work
- [x] **Phase 4 (Extended Pi 5 Telemetry — `v0.5.0`, verified on RPi 5 HAOS 18.5 / Core 2026.12.2 / Kernel `6.18.59-haos-raspi`):** Pure-Python stdlib `/dev/vcio` mailbox client (`pmic_read_adc` + `get_throttled` fallback), Device Tree `/chosen/power/*` + `/chosen/bootloader/*`, `/sys/class/rtc/rtc0/*`, `/sys/class/nvme/nvme*/` + secondary `temp*_input`, and `thermal_zone0/trip_point_*`.
- [ ] **Phase 5 — Companion Home Assistant Core (`rpi_power`) Integration Improvements** (deferred pending upstream `shenxn/rpi-bad-power#6` alignment).

---

## 6. Development, Testing & Release Guidelines

### Mandatory Workflow Rules
1. **Always execute tests BEFORE and AFTER improvements:**
   - Run the full check/test baseline **before** editing code so pre-existing state is known.
   - Re-run all linters, strict type checks, tests (with branch coverage), and package builds **after** every change before committing or pushing.
2. **Always check Home Assistant Core `rpi_power` compatibility:**
   - Inspect live `homeassistant/components/rpi_power` (`__init__.py`, `binary_sensor.py`, `config_flow.py`, `manifest.json`, and `tests/components/rpi_power`) and ensure [`tests/test_ha_compat.py`](tests/test_ha_compat.py) passes.
3. **Always test live on Raspberry Pi 5 Home Assistant after releases:**
   - Every release affecting the Marketplace integration or hardware telemetry must be tested live on Marco's Raspberry Pi 5 Home Assistant instance: upgrade via `ha_manage_hacs`, restart Home Assistant via `ha_restart(confirm=True)`, and verify live diagnostics, entities, and `ha_get_logs(source="system")` / `ha_get_logs(source="error_log")` for zero errors or warnings.

### Local Toolchain Commands (Always use `uv`)
```bash
uv sync --all-groups
uv run ruff check .
uv run ruff format --check .
uv run mypy rpi_bad_power_ng rpi_bad_power tests
uv run pytest
uv build
```
- **Branch coverage floor:** `fail_under = 95` (configured in `pyproject.toml`).
- **Test against real files:** Prefer `pytest`'s `tmp_path` + `monkeypatch` over custom `open()` mocks so newline, whitespace, symlink, permission, and file-descriptor edge cases are genuinely exercised.
- **Never swallow exceptions:** Context managers (`__exit__` / `__aexit__`) must return `None` / `False` unless explicitly suppressing a documented exception.

### CI/CD & PyPI Publish Safety
- `.github/workflows/publish.yml` is strictly gated on `on: release: types: [published]` (and manual `workflow_dispatch`) using PyPI Trusted Publishing (`pypa/gh-action-pypi-publish@release/v1` with OIDC + attestations). **Never** add `push` triggers to `publish.yml`.
- Verify `ci.yml` and `codeql-analysis.yml` pass on `master` before creating a GitHub release/tag.

### Git & Identity Hygiene
- Use atomic Conventional Commits (`fix:`, `feat:`, `test:`, `build:`, `ci:`, `docs:`, `refactor:`).
- Verify GitHub account (`marcomsousa`) and per-repo author (`Marco Sousa <marcomsousa@gmail.com>`) before committing or pushing.
