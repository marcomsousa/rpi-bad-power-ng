# rpi-bad-power-ng

[![PyPI](https://img.shields.io/pypi/v/rpi-bad-power-ng)](https://pypi.org/project/rpi-bad-power-ng/)
[![Downloads](https://static.pepy.tech/badge/rpi-bad-power-ng)](https://pepy.tech/projects/rpi-bad-power-ng)
[![CI](https://github.com/marcomsousa/rpi-bad-power-ng/actions/workflows/ci.yml/badge.svg)](https://github.com/marcomsousa/rpi-bad-power-ng/actions/workflows/ci.yml)
[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/marcomsousa/rpi-bad-power-ng-marketplace)
[![Python 3.12+](https://img.shields.io/pypi/pyversions/rpi-bad-power-ng)](https://pypi.org/project/rpi-bad-power-ng/)
[![License: MIT](https://img.shields.io/github/license/marcomsousa/rpi-bad-power-ng)](LICENSE)
[![FOSSA Status](https://app.fossa.com/api/projects/git%2Bgithub.com%2Fmarcomsousa%2Frpi-bad-power-ng.svg?type=shield)](https://app.fossa.com/projects/git%2Bgithub.com%2Fmarcomsousa%2Frpi-bad-power-ng?ref=badge_shield)

Next-generation, zero-dependency Python library to detect Raspberry Pi bad power supply (under-voltage) and firmware throttling directly from Linux `sysfs`.

`rpi-bad-power-ng` is an actively maintained, independent continuation of [`shenxn/rpi-bad-power`](https://github.com/shenxn/rpi-bad-power). It ships both the non-colliding **`rpi_bad_power_ng`** namespace (recommended for Marketplace/HACS integrations to avoid `rpi-bad-power==0.1.0` shadowing) and the **`rpi_bad_power`** Python package name as a **100% drop-in replacement** for Home Assistant Core's built-in [Raspberry Pi Power Supply Checker (`rpi_power`)](https://www.home-assistant.io/integrations/rpi_power/) integration.

## Highlights

- **Zero third-party runtime dependencies** — pure Python standard library (`>=3.12`), PEP 561 typed (`py.typed`).
- **Dual namespace (`rpi_bad_power_ng` + `rpi_bad_power` shim)** — avoids module shadowing in Home Assistant when co-installed alongside built-in `rpi_power`, while preserving 100% drop-in compatibility with `new_under_voltage()`, `UnderVoltage.get()`, and all legacy constants/classes.
- **Hardened sysfs discovery & error handling** — safely skips unreadable/hotplugged `hwmon*` entries, verifies `in0_lcrit_alarm` readability, strips whitespace cleanly, and raises structured `RpiBadPowerError` (subclass of `OSError`).
- **Event-driven kernel push (`sysfs_notify`)** — `UnderVoltageNew.async_watch()` monitors `in0_lcrit_alarm` via Linux `POLLPRI | POLLERR` with non-blocking `aclose()` (`asyncio.to_thread` thread join) so transient voltage sags are caught immediately instead of missed between 30-second polls.
- **Full `get_throttled` bitmask telemetry** — decode active and sticky under-voltage, frequency-capping, throttling, and soft temperature flags via `ThrottledStatus` / `get_throttled_status()`, with automatic pure-Python `/dev/vcio` fallback on modern Raspberry Pi 5 kernels where legacy sysfs `get_throttled` is absent.
- **Pure-Python `/dev/vcio` PMIC telemetry** — read Raspberry Pi 5 `pmic_read_adc` (`EXT5V_V`, `VDD_CORE_V`/`VDD_CORE_A`, `BATT_V`, total rail power `W`, and all individual voltage/current rails) directly via Linux mailbox `ioctl` without `vcgencmd` or external dependencies.
- **Board identity & sysfs hardware telemetry** — read Raspberry Pi model, decoded revision (RAM/SoC/manufacturer/PCB rev), serial, kernel release, bootloader metadata, and Pi 5 Device Tree USB-PD negotiation (`official_rpi_psu`, `usb_max_current_enabled`, over-current flags, decoded PDO profiles) via `get_board_info()`, plus single-pass `hwmon` CPU/RP1/NVMe temperatures & controller/PCIe link metadata, thermal trip points, active cooler / PoE HAT fan RPM/PWM/cooling state, CPU frequency, RTC backup battery voltages, and optional PMIC metrics via `get_hardware_metrics()`.

## Installation

```bash
uv add rpi-bad-power-ng
```

Or with `pip`:

```bash
pip install rpi-bad-power-ng
```

## Home Assistant Marketplace / HACS Integration

The companion custom integration [`marcomsousa/rpi-bad-power-ng-marketplace`](https://github.com/marcomsousa/rpi-bad-power-ng-marketplace) (`rpi_power_ng`) is now included in the official **Home Assistant Marketplace (2026.11+) / HACS default catalog** — no custom repository required.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=marcomsousa&repository=rpi-bad-power-ng-marketplace&category=integration)

## Compatibility

Requires Linux kernel **4.14+** on Raspberry Pi hardware (including Home Assistant OS and read-only Docker containers, without `vcgencmd` or root privileges):

- **Linux 4.19+ (through Raspberry Pi 5):** `raspberrypi-hwmon` via `/sys/class/hwmon/hwmon*/in0_lcrit_alarm` ([raspberrypi/linux#2706](https://github.com/raspberrypi/linux/pull/2706)) — supports both synchronous polling and real-time `sysfs_notify` push watching.
- **Linux 4.14–4.19 (legacy):** `/sys/devices/platform/soc/soc:firmware/get_throttled` ([raspberrypi/linux#2397](https://github.com/raspberrypi/linux/pull/2397)).

## Usage

### Synchronous polling (Home Assistant drop-in API)

```python
from rpi_bad_power import RpiBadPowerError, new_under_voltage

under_voltage = new_under_voltage()
if under_voltage is None:
    print("System not supported.")
else:
    try:
        if under_voltage.get():
            print("Under-voltage detected!")
        else:
            print("Voltage is normal.")
    except RpiBadPowerError as err:
        print(f"Failed to read power status: {err}")
```

### Real-time async push notifications (`sysfs_notify`)

```python
import asyncio
from rpi_bad_power import new_under_voltage


async def main() -> None:
    under_voltage = new_under_voltage()
    if under_voltage is None:
        print("System not supported.")
        return

    if under_voltage.supports_push:
        async with under_voltage.async_watch() as watcher:
            async for is_under_voltage in watcher:
                print(f"Under-voltage state: {is_under_voltage}")
    else:
        print(f"Legacy fallback (polling only): {under_voltage.get()}")


asyncio.run(main())
```

### Full `get_throttled` bitmask decoding

```python
from rpi_bad_power import ThrottledStatus, get_throttled_status

status = get_throttled_status()
if status is not None:
    print(f"Active issues: {status.any_active}, occurred: {status.any_occurred}")
    print(f"Under-voltage active={status.under_voltage}, throttled={status.throttled}")

# Or parse a raw hexadecimal bitmask directly (e.g. from vcgencmd get_throttled):
decoded = ThrottledStatus.from_hex("0x50005")
assert decoded.under_voltage and decoded.throttled_occurred
```

### Board identity, USB-PD, PMIC & sysfs hardware telemetry

```python
from rpi_bad_power_ng import get_board_info, get_hardware_metrics

board = get_board_info()
print(
    board.model,
    board.memory_mb,
    board.processor,
    board.kernel_version,
    board.psu_max_current_ma,
)
if board.power_supply:
    print(
        "Official PSU:",
        board.power_supply.official_rpi_psu,
        "USB-PD profiles:",
        [pdo.label for pdo in board.power_supply.usb_pd_pdos],
    )

hw = get_hardware_metrics(include_pmic=True)
print(f"CPU={hw.cpu_temperature_c}°C RP1={hw.rp1_temperature_c}°C")
if hw.pmic:
    print(f"EXT5V={hw.pmic.ext5v_v}V Total PMIC={hw.pmic.total_power_w}W")
if hw.fan:
    print(f"Fan={hw.fan.rpm} RPM ({hw.fan.pwm_percent}%)")
if hw.cpu_frequency:
    print(f"CPU freq={hw.cpu_frequency.current_mhz} MHz ({hw.cpu_frequency.governor})")
if hw.nvme:
    print(
        f"NVMe={hw.nvme.temperature_c}°C ({hw.nvme.model}, {hw.nvme.pcie_link_speed})"
    )
```

## Development

```bash
uv sync --all-groups
uv run ruff check .
uv run ruff format --check .
uv run mypy rpi_bad_power_ng rpi_bad_power tests
uv run pytest
```

## Credits

- Originally created in Home Assistant custom components as [`custom-components/sensor.rpi_power`](https://github.com/custom-components/sensor.rpi_power) by [@swetoast](https://github.com/swetoast) and later maintained by [@shenxn](https://github.com/shenxn).
- Standalone library originally published by [@shenxn](https://github.com/shenxn) in [`shenxn/rpi-bad-power`](https://github.com/shenxn/rpi-bad-power).
- Maintained as `rpi-bad-power-ng` by [@marcomsousa](https://github.com/marcomsousa) under the MIT License.


## License
[![FOSSA Status](https://app.fossa.com/api/projects/git%2Bgithub.com%2Fmarcomsousa%2Frpi-bad-power-ng.svg?type=large)](https://app.fossa.com/projects/git%2Bgithub.com%2Fmarcomsousa%2Frpi-bad-power-ng?ref=badge_large)