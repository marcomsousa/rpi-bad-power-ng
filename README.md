# rpi-bad-power-ng

[![PyPI](https://img.shields.io/pypi/v/rpi-bad-power-ng)](https://pypi.org/project/rpi-bad-power-ng/)
[![Downloads](https://static.pepy.tech/badge/rpi-bad-power-ng)](https://pepy.tech/projects/rpi-bad-power-ng)
[![CI](https://github.com/marcomsousa/rpi-bad-power-ng/actions/workflows/ci.yml/badge.svg)](https://github.com/marcomsousa/rpi-bad-power-ng/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/pypi/pyversions/rpi-bad-power-ng)](https://pypi.org/project/rpi-bad-power-ng/)
[![License: MIT](https://img.shields.io/github/license/marcomsousa/rpi-bad-power-ng)](LICENSE)

Next-generation, zero-dependency Python library to detect Raspberry Pi bad power supply (under-voltage) and firmware throttling directly from Linux `sysfs`.

`rpi-bad-power-ng` is an actively maintained, independent continuation of [`shenxn/rpi-bad-power`](https://github.com/shenxn/rpi-bad-power). It ships both the non-colliding **`rpi_bad_power_ng`** namespace (recommended for Marketplace/HACS integrations to avoid `rpi-bad-power==0.1.0` shadowing) and the **`rpi_bad_power`** Python package name as a **100% drop-in replacement** for Home Assistant Core's built-in [Raspberry Pi Power Supply Checker (`rpi_power`)](https://www.home-assistant.io/integrations/rpi_power/) integration.

## Highlights

- **Zero third-party runtime dependencies** — pure Python standard library (`>=3.12`), PEP 561 typed (`py.typed`).
- **Dual namespace (`rpi_bad_power_ng` + `rpi_bad_power` shim)** — avoids module shadowing in Home Assistant when co-installed alongside built-in `rpi_power`, while preserving 100% drop-in compatibility with `new_under_voltage()`, `UnderVoltage.get()`, and all legacy constants/classes.
- **Hardened sysfs discovery & error handling** — safely skips unreadable/hotplugged `hwmon*` entries, verifies `in0_lcrit_alarm` readability, strips whitespace cleanly, and raises structured `RpiBadPowerError` (subclass of `OSError`).
- **Event-driven kernel push (`sysfs_notify`)** — `UnderVoltageNew.async_watch()` monitors `in0_lcrit_alarm` via Linux `POLLPRI | POLLERR` with non-blocking `aclose()` (`asyncio.to_thread` thread join) so transient voltage sags are caught immediately instead of missed between 30-second polls.
- **Full `get_throttled` bitmask telemetry** — decode active and sticky under-voltage, frequency-capping, throttling, and soft temperature flags via `ThrottledStatus` / `get_throttled_status()`.
- **Board identity & sysfs hardware telemetry** — read Raspberry Pi model, decoded revision (RAM/SoC/manufacturer/PCB rev), serial, kernel release, and Pi 5 negotiated USB-PD `psu_max_current_ma` (`get_board_info()`), plus single-pass `hwmon` CPU/RP1/NVMe temperatures, active cooler / PoE HAT fan RPM/PWM/cooling state, and CPU frequency (`get_hardware_metrics()`), purely via read-only Linux procfs/sysfs.

## Installation

```bash
uv add rpi-bad-power-ng
```

Or with `pip`:

```bash
pip install rpi-bad-power-ng
```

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

### Board identity & sysfs hardware telemetry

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

hw = get_hardware_metrics()
print(f"CPU={hw.cpu_temperature_c}°C RP1={hw.rp1_temperature_c}°C")
if hw.fan:
    print(f"Fan={hw.fan.rpm} RPM ({hw.fan.pwm_percent}%)")
if hw.cpu_frequency:
    print(f"CPU freq={hw.cpu_frequency.current_mhz} MHz ({hw.cpu_frequency.governor})")
if hw.nvme:
    print(f"NVMe={hw.nvme.temperature_c}°C")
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
