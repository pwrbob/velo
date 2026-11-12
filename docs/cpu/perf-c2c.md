# perf c2c on AMD EPYC

- **Source:** <https://man7.org/linux/man-pages/man1/perf-c2c.1.html>
- **Archived:** 2026-11-06.
- **Copyright:** the perf authors; man page distributed with perf.
  Excerpt for offline reference.

## What it is

`perf c2c` (Cache To Cache) finds cachelines with contended accesses,
especially HITM (hit-modified) transfers between cores. It records
memory addresses, access type and load latency, then reports the most
expensive cachelines and the offsets inside them.

On **AMD** it uses the **IBS op PMU**; the manual notes that, due to
hardware limits, `perf c2c` is not supported on Zen3 CPUs. Zen4
(EPYC 9004, this server) exposes IBS op sampling, but the kernel must
allow it.

## Basic workflow

```sh
perf c2c record -- ./your-benchmark
perf c2c report --stdio
```

Default AMD events are `ibs_op//` (or `ibs_op/ldlat=30/` when latency
filtering is available). `--ldlat` accepts 128-2048 on supported AMD
parts and is ignored elsewhere. `perf c2c record -e list` shows the
available events.

The report is two views:

1. shared cachelines, sorted by cost, with remote/local HITM, LLC and
   DRAM hit counts, and the CPUs/nodes involved;
2. per-offset detail with the code address, symbol, PID/TID and
   source line.

Useful flags: `--stdio` (terminal-friendly), `--stats` (statistics only),
`-N/--node-info` (adds NUMA node detail), `--show-all` (do not hide
small HITM percentages), `-c/--coalesce` (`tid`, `pid`, `iaddr`, `dso`),
`-d/--display` (`rmt`, `lcl`, `tot`, `peer`).

## Prerequisites and this server

`perf c2c` needs a working `perf_event` interface. This server currently
has:

```text
/proc/sys/kernel/perf_event_paranoid = 4
```

and `perf stat -e cycles true` is refused for an unprivileged user.
Counters therefore need an operator decision: lower
`kernel.perf_event_paranoid` (for example to 1 or 0) or grant
`CAP_PERFMON`/`CAP_SYS_ADMIN`. Do not change it during a campaign, and
record the change.

When counters are unavailable, use `perf record` only if permitted,
otherwise fall back to `turbostat` for frequency/power and to
`numastat`/`/proc/<pid>/numa_maps` for placement. A profiler is for
finding a mechanism, not for producing the A/B verdict; the campaign
comparison remains the evidence.
