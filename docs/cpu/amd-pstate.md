# amd-pstate, EPP and frequency control

- **Source:** <https://docs.kernel.org/admin-guide/pm/amd-pstate.html>
- **Archived:** 2026-11-06 (kernel 7.4.0-rc2 tree; this server runs 6.8).
- **Copyright:** © 2021 Advanced Micro Devices, Inc.; kernel
  documentation. Excerpt for offline reference.

## What it is

`amd-pstate` drives CPU frequency through ACPI CPPC (Collaborative
Processor Performance Control), which exposes a continuous performance
scale instead of the three P-states of the legacy ACPI driver. It uses
the normal cpufreq governors (`schedutil`, `ondemand`, ...) and provides
`amd_pstate` sysfs attributes. If the platform does not expose `_CPC`,
the kernel falls back to `acpi-cpufreq`.

CPPC has these capability levels: highest, nominal (sustained),
lowest non-linear (most efficient), and lowest. The driver writes
minimum, maximum, desired performance and the Energy Performance
Preference (EPP) hint.

## EPP

`energy_performance_preference` accepts a named profile or an integer
0-255. Lower values bias toward performance, higher values toward
energy efficiency; `default` means firmware chooses, `custom` allows an
integer, and `dynamic` changes with AC/battery and platform profile.
Read the available names from
`energy_performance_available_preferences`.

## Driver modes

| Kernel parameter | Mode | Behaviour |
| --- | --- | --- |
| `amd_pstate=active` | active / autonomous | hardware chooses within min/max and EPP |
| `amd_pstate=passive` | non-autonomous | OS writes the desired performance |
| `amd_pstate=guided` | guided | OS sets a min/max window; hardware picks inside it |

In short: passive mode uses the `amd_pstate` driver; active mode uses
`amd_pstate_epp` and lets the platform apply EPP; guided mode gives the
platform a min/max window. The mode can also be changed through
`/sys/devices/system/cpu/amd_pstate/status`.

Preferred cores (`amd-pstate` preferred core) let the scheduler prefer
cores that reach higher frequency at lower voltage. It is enabled by
default on supported parts; `amd_prefcore=disable` turns it off.

## What to check on this server

```sh
cat /sys/devices/system/cpu/amd_pstate/status
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_driver
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
cat /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors
cat /sys/devices/system/cpu/cpufreq/boost
```

Current state (2026-11-06): the active driver is **`acpi-cpufreq`**,
governor **`schedutil`**, boost **enabled** (1), and there is no
`energy_performance_preference` file on this path. `amd_pstate` is not
in use. Do not change the driver or governor in the middle of a
campaign; if you change it between campaigns, record it in the run note.

## Measurement cautions

- Boost (CPB) makes short runs look faster than sustained runs. Compare
  interleaved A/B samples, not two single runs.
- `schedutil` reacts to load; a cold start and a warmed loop can see
  different frequencies. Warm up before the measured region.
- `turbostat` shows the effective frequency, package power and
  throttling per package; use it to explain a surprising result.
- The AMD P-State tracer (`amd_pstate_trace.py`) and the `amd_pstate_perf`
  tracepoint can show desired/actual performance, if the kernel is
  configured with tracing.
