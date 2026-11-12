# CPU optimization on this server

Offline references and field notes for CPU work on the AMD EPYC host.
Read this before proposing a CPU optimization, then open the source
document for the mechanism you intend to use. These notes are about the
hardware and the operating system; they do not name a benchmark target.

## This host (verified 2026-11-06)

| Property | Value |
| --- | --- |
| CPU | 2 x AMD EPYC 9654 (Zen 4, Genoa), 96 cores each |
| Cores / threads | 192 physical / 384 with SMT2 |
| NUMA | 8 nodes (NPS4 per socket), 24 physical cores per node |
| Memory | ~96 GB per node, ~772 GB total |
| L3 | 768 MB total, 96 MB per node (3 CCDs x 32 MB) |
| Distances | 10 local, 12 same socket, 32 cross socket |
| SMT siblings | CPU `n` and `n+192` share a core |
| Kernel | 6.8.0-147-generic |
| Frequency | `acpi-cpufreq`, `schedutil`, boost enabled |
| THP | anonymous `madvise`, defrag `madvise`, 2 MB PMD, shmem `never` |
| AutoNUMA | `numa_balancing = 1` |
| Perf counters | `perf_event_paranoid = 4` (unprivileged `perf stat` refused) |
| Tools | `numactl`, `numastat`, `taskset`, `chrt`, `turbostat`, `perf` |

Node layout:

```
socket 0: nodes 0-3  physical 0-95    SMT 192-287
socket 1: nodes 4-7  physical 96-191  SMT 288-383
node n:   physical 24n .. 24n+23      SMT 192+24n .. 192+24n+23
```

## The short version

1. **Bind before you allocate.** `numactl --physcpubind=... --membind=...`
   sets the policy for the process and its children; first touch then
   allocates on the intended node. Binding CPUs without binding memory
   is the common mistake.
2. **Use one node for a serial/latency benchmark**, one socket for four
   nodes, or one process per node for the whole machine. Do not let the
   scheduler and first-touch choose a random pair.
3. **Pin physical cores for per-core numbers** (`0-23` on node 0), and
   include siblings only when production will use them.
4. **Keep the policy for the whole campaign.** Do not change NPS, SMT,
   governor, EPP, THP or AutoNUMA between A and B; if you must, record it
   and re-baseline.
5. **Measure, do not guess.** `velo` still decides the verdict; these
   notes only make the measurement honest and give you mechanisms to try.

## NUMA playbook

AMD's HPC guide recommends **NPS4** for HPC and highly parallel
workloads that pin threads and memory; it divides each socket into four
quadrants of 3 CCDs, 3 UMCs and one I/O hub. NPS1 is the default for
most workloads and is the fallback when the workload is not NUMA-aware.
See [amd-58002-hpc-tuning.md](amd-58002-hpc-tuning.md) and
[amd-58011-bios-workload-tuning.md](amd-58011-bios-workload-tuning.md).

| Workload | Command |
| --- | --- |
| serial, latency-sensitive | `numactl --physcpubind=0 --membind=0 -- cmd` |
| one node, all 24 physical cores | `numactl --physcpubind=0-23 --membind=0 -- cmd` |
| one socket | `numactl --cpunodebind=0-3 --membind=0-3 -- cmd` |
| one process per node | loop `numactl --physcpubind=24n-24n+23 --membind=n -- worker` |
| bandwidth-bound | `numactl --interleave=all -- cmd` |
| long-lived, adaptive | `numactl --balancing --membind=0 -- cmd` |

Check the result:

```sh
numactl --show
numastat -p <pid>
grep -E 'N[0-7]=' /proc/<pid>/numa_maps | head
```

High `numa_foreign`/`other_node` means the binding did not take effect,
or pages were allocated before the binding. See
[linux-numa-memory-policy.md](linux-numa-memory-policy.md) and
[numactl.md](numactl.md).

AutoNUMA is on by default here. It is a kernel balancing mechanism, not
NUMA itself. For first-class NUMA support, code should use explicit
placement (CPU affinity and memory policy) rather than rely on the
kernel's automatic balancing. AMD's HPC guide says most HPC
applications benefit from disabling NUMA balancing (`echo 0 >
/proc/sys/kernel/numa_balancing`); that is a statement about automatic
rebalancing, not about turning off NUMA. If you keep it on, rely on
interleaved A/B sampling and record it.

## Writing NUMA-first code

The hardware is NUMA; treat placement as part of the design, not an
afterthought.

1. **Allocate after binding.** Bind the thread/process to its node before
   the first touch of the data it will use. First touch decides the node.
2. **One worker per node, or one socket per process group.** Give each
   worker a local arena and local input; do not share hot data across
   nodes. If threads must share, keep the sharing inside one node or
   interleave the shared region deliberately.
3. **Use the OS policy, not APIC-ID guesses.** AMD explicitly warns not
   to infer topology from APIC ID or CCX ordering. Read
   `/sys/devices/system/node/node*/cpulist` and use `numactl`,
   `set_mempolicy(2)`, `mbind(2)` or `libnuma`.
4. **Align partitions to the page/THP size.** False sharing across a
   huge page can put one thread's data on a remote node. Pad per-thread
   regions to at least the THP size.
5. **Verify.** `numastat -p <pid>` and `/proc/<pid>/numa_maps` should
   show local hits; a high `other_node` means the placement failed.
6. **Do not depend on AutoNUMA for correctness or performance.** It is a
   best-effort migration heuristic; explicit placement is the contract.

## Huge pages

Anonymous THP is `madvise`-only and 2 MB on this host. A large heap that
never calls `madvise` gets 4 KB pages. For a long-lived hot region, call
`madvise(MADV_HUGEPAGE)` or run the campaign with `enabled=always` and
record the change. THP does not bypass NUMA policy; bind before first
touch. Details: [transparent-hugepages.md](transparent-hugepages.md).

## Frequency and power

The active driver is `acpi-cpufreq` with `schedutil` and boost enabled.
There is no EPP file on this path. `amd-pstate` (active/passive/guided,
EPP, preferred cores) is the modern alternative and is documented in
[amd-pstate.md](amd-pstate.md). Do not switch drivers or governors in
the middle of a campaign. `turbostat` can show the effective frequency
and package power when a result looks surprising.

Two host-level settings are worth trying for a latency-sensitive
campaign, and both must be recorded in the campaign note:

- **Governor to `performance`** so the CPU uses the highest available
  frequency as soon as it is active:
  `cpupower frequency-set -g performance`. This is the SUSE
  recommendation for EPYC 9004; see
  [suse-sles15sp4-epyc-9004.md](suse-sles15sp4-epyc-9004.md).
- **C-states:** AMD's BIOS guide says leave **Global C-State Control**
  enabled and strongly recommends not disabling it; for low-latency or
  low-jitter work, disable **DF C-states** instead. The SUSE guide
  suggests `processor.max_cstate=2` for latency-sensitive workloads.
  These are different levers; pick one, apply it to both SMT siblings,
  and record it. See [amd-58011-bios-workload-tuning.md](amd-58011-bios-workload-tuning.md)
  and [amd-58002-hpc-tuning.md](amd-58002-hpc-tuning.md).

Do not change the governor or the C-state limit between A and B; either
set it before the campaign and keep it, or re-baseline.

## Profiling

`perf_event_paranoid` is 4, so unprivileged hardware counters are
refused. `perf c2c` on AMD uses IBS; it also needs the counter
interface opened. Ask the operator to lower the sysctl or grant
`CAP_PERFMON`/`CAP_SYS_ADMIN`, record the change, and use the profile to
find a mechanism, not to replace the campaign verdict. When counters are
unavailable, `turbostat` and `numastat` still answer frequency and
placement questions. See [perf-c2c.md](perf-c2c.md).

## Compiler and build

Zen 4 supports AVX-512; `-march=znver4` / `-march=native` expose it, but
larger vectors and code size can hurt. `-mtune=znver4` tunes scheduling
without requiring new instructions. `-O3`, LTO and PGO are all
workload-specific: measure them with the real input mix. Start with
[compiler-tuning.md](compiler-tuning.md) and record compiler, flags,
build type and training set.

## Using this with velo

`velo` spawns build and benchmark children, and affinity/memory policies
are inherited. Pin the whole campaign, not individual rows:

```sh
numactl --physcpubind=0-23 --membind=0 \
    uv run velo campaign --manifest ... --suite ... --ref-a ... --ref-b ...
```

- Record the binding in the campaign note; it is not part of the build
  key, so a bare `--ref-a`/`--ref-b` comparison does not remember it.
- The quiet-host check measures **host-wide** CPU. A campaign pinned to
  node 0 still sees load on the other nodes; use `--force` only for a
  deliberate shared-host run and record why.
- Container runs do not currently expose a cpuset/memory binding; run
  the binding around the container or use local mode.
- Run one campaign at a time: the workspace lock enforces it.

## Source documents

| File | Covers |
| --- | --- |
| [linux-numa-memory-policy.md](linux-numa-memory-policy.md) | memory-policy scopes, modes, flags, APIs, first touch |
| [numactl.md](numactl.md) | `numactl` options and examples |
| [numastat.md](numastat.md) | hit/miss counters and per-process placement |
| [amd-pstate.md](amd-pstate.md) | CPPC, EPP, driver modes, frequency |
| [transparent-hugepages.md](transparent-hugepages.md) | THP controls, madvise, monitoring |
| [perf-c2c.md](perf-c2c.md) | cacheline contention on AMD IBS |
| [compiler-tuning.md](compiler-tuning.md) | `-march`/`-mtune`, `-O3`, LTO, PGO |
| [amd-58002-hpc-tuning.md](amd-58002-hpc-tuning.md) | AMD 58002 HPC guide: NUMA/NPS, SMT, C-states, THP, NUMA balancing, security |
| [amd-58011-bios-workload-tuning.md](amd-58011-bios-workload-tuning.md) | AMD 58011 BIOS guide: SMT, C-states, power/determinism, NPS, memory interleaving, link speed |
| [amd-epyc-9004-tuning.md](amd-epyc-9004-tuning.md) | local EPYC notes: NPS, SMT, BIOS, memory channels |
| [suse-sles15sp4-epyc-9004.md](suse-sles15sp4-epyc-9004.md) | supplementary OS-level guide: governor, C-states, binding, THP, mitigations |

## Staleness and copyright

These are snapshots taken on 2026-11-06 from the URLs in each file. The
kernel, AMD firmware and tool versions move; re-check the live source
when a detail matters, and prefer the live page where it differs. The
files are excerpts for offline reading, not a relicense: copyright
remains with the kernel community, the man-page authors, the Free
Software Foundation, AMD and SUSE as noted in each file. The local hardware
facts were verified with `lscpu`, `numactl --hardware`, sysfs and
`/proc/cpuinfo`.
