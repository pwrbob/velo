# SUSE: Optimizing Linux for AMD EPYC 9004 with SLES 15 SP4

- **Source:** *Optimizing Linux for AMD EPYC 9004 Series Processors with
  SUSE Linux Enterprise 15 SP4*, SUSE Best Practices, Tuning & Performance,
  <https://documentation.suse.com/sbp/tuning-performance/html/SBP-AMD-EPYC-4-SLES15SP4/index.html>
  (document date 2025-04-24).
- **Authors:** Mel Gorman, Martin Jambor, Dario Faggioli (SUSE); Brent
  Hollingsworth (AMD).
- **Archived:** 2026-11-06.
- **Copyright:** SUSE LLC and the authors. This is a condensed working
  transcription of the relevant sections, not a relicense. The SUSE
  document is authoritative; check the live page where it differs.

## What this document covers

Tuning of compute-intensive workloads on the 4th Generation AMD EPYC 9004
(Classic and Dense) on SLES 15 SP4. It covers architecture, NUMA and CPU
binding, memory and interrupt placement, power management, transparent
huge pages, security mitigations, profiling, and compiler selection. It is
a useful **supplementary** OS-level source; AMD's 58002 and 58011 are the
primary hardware/BIOS references for this CPU.

## Architecture

- 4th Gen EPYC is a multi-chip module: 12 compute dies plus one central IO
  die, 13 dies per socket. Each 8-core CCD/CCX has its own L1-L3 cache.
- 96 cores / 192 threads per socket with SMT, 12 DDR5 memory channels, 12
  memory controllers. Up to 40.6 GB/s per channel, ~487 GB/s per socket.
- The Dense variant has 8 CCDs with 2 CCXs each, 128 cores/socket, half
  the L3 per CCD, and lower peak frequency.
- All memory channels should be populated; a missing DIMM costs bandwidth
  for a whole node.

## Topology and NUMA

- `numactl --hardware` shows `node cpus` and the distance table. The
  example in the paper has two nodes (one per socket) with local distance
  10 and cross-socket distance 32.
- The distance is a relative estimate, not a measured latency.
- The paper notes that the "slight differences in access latency even to
  local memory" are visible as multiple nodes; the **NPS** value in the
  BIOS changes how many nodes are exposed. **The paper does not give a
  specific NPS0/NPS1/NPS2/NPS4 recommendation**; it only says that
  changing NPS exposes additional nodes and changes the distance table.
- Cache topology is visible in `/sys/devices/system/cpu/cpuN/cache`.

## Memory and CPU binding

- The default policy is local: `malloc`/`mmap` reserve address space and
  physical memory is allocated on first touch, local to the accessing CPU.
  File mappings are not guaranteed to be local.
- `taskset` sets CPU affinity; `numactl` sets CPU and memory policy and
  can be simpler than `taskset`.
- `numactl --cpunodebind=N` and `--membind=N` are the preferred way to
  bind a process to a node. `--interleave` is a policy for when a
  workload exceeds one node and predictable latency is needed.
- Binding to a single CCD is better than a single core when the workload
  shares L3 with threads; SLES 15 SP4's scheduler is aware of the cache
  topology, so this is less necessary than on earlier generations.
- `vm.zone_reclaim_mode=1` is a last-resort locality measure; the paper
  warns about reclaim stalls and data loss.

## Hazards with CPU binding

- Remote memory access when the CPU is bound to a node but memory is
  allocated elsewhere, or IO buffers are on a remote node.
- `irqbalance` may be making good decisions; disable it only when
  network/IO latency is extreme, and route interrupts manually to local
  CPUs.
- Binding to a single CPU can be worse than binding to a CCD, because
  threads sharing a cache cannot migrate to idle CPUs.
- Binding many tasks to a small set of CPUs can oversaturate a subset.

## cpusets and memory cgroups

- cpusets isolate workloads in exclusive mode; they are better than
  affinity for protecting a workload from interference, but they have
  more overhead than policy.
- memcg limits memory; when a limit is exceeded, the process stalls
  directly. Watch `allocstall` in `/proc/vmstat`.

## Storage and interrupts

- The paper's high-performance-storage section recommends pinning
  interrupts to the local node and disabling `irqbalance` when the
  device is high-performance and the application is latency-sensitive.

## Memory utilization and saturation

- `ps`/`pidstat` VSZ/RSS are misleading with shared memory; use
  `/proc/pid/smaps` and `/proc/pid/smaps_rollup` (PSS).
- `/proc/vmstat` counters: `numa_hit`, `numa_miss`, `numa_foreign`,
  `numa_interleave`, `numa_local`, `numa_other`. For the local policy,
  `numa_hit`/`numa_miss` are the ones that matter; a `numa_miss` rising
  means the node is filling.
- Reclaim is visible in `pgscan_kswapd`/`pgsteal_kswapd`; direct reclaim
  in `pgscan_direct`/`pgsteal_direct`.
- `numastat` reports the same counters.
- `psi=1` on the kernel command line enables Pressure Stall Information
  under `/proc/pressure`.

## Power management

- **P-States** are performance states; **C-States** are idle states. Lower
  C-states save power but have higher exit latency. On EPYC 7003/9004,
  spare power can boost cores or the Infinity links.
- SLES uses the **`acpi_cpufreq`** driver. It cannot boost above the
  stated maximum frequency, and a target frequency uses the highest
  P-state below it.
- **Setting the governor to `performance`** makes the hardware use the
  highest available frequency as soon as possible. The paper's command:

  ```sh
  cpupower frequency-set -g performance
  ```

  Persist it across reboots with an init script, `udev`, or a one-shot
  `systemd` unit. `turbostat` still shows idle CPUs at a low frequency.
- **If exiting idle causes a latency bottleneck**, restrict C-states with
  `processor.max_cstate=2` on the kernel command line. The paper states
  C1 exit latency is expected to be very low on EPYC 9004, but allowing
  C2 reduces idle-loop interference and is "the best state overall".
  If SMT is enabled, set the idle state on **both siblings**.
- `cpupower idle-info` lists available P-states; `cpupower idle-set`
  sets the max idle state per core.
- Workloads most affected by power management: synchronously
  communicating threads, frequently idling workloads, low CPU
  utilization, and wakeup-latency-sensitive threads.

## Transparent huge pages

- THP can help or hurt. Latency-sensitive workloads may suffer from
  longer fault times; `khugepaged` can stall allocation. Set
  `khugepaged/alloc_sleep_millisecs` large to keep THP opportunistic
  without stalls.
- Disable via kernel command line `transparent_hugepage=disable`, sysfs
  `/sys/kernel/mm/transparent_hugepage/enabled`, or per-process
  `prctl(PR_SET_THP_DISABLE)`.

## Security mitigations

- EPYC 9004 is immune to Meltdown, L1TF, MDS, MMIO stale data, Retbleed,
  SRBDS, TSX async abort. It is vulnerable to Spectre v1 and v2 and
  Speculative Store Bypass.
- `mitigations=off` disables all mitigations; on EPYC 9004 the gain is
  "marginal" and the paper advises leaving mitigations on unless the
  server is trusted and runs only known code.

## Hardware-based profiling

- `perf record -a -e cycles sleep 30` for a system-wide profile;
  `perf record -e cycles command` for a workload. Tracepoints and
  `perf`/`trace-cmd` probes are available for OS-level detail.

## Compiler selection

- SLES 15 SP4 ships GCC 7 (no awareness of EPYC 7002+). The Developer
  Tools Module has GCC 11 (supports `znver3`). The paper's minimum
  recommendation is `-march=znver3` when rebuilding from source; check
  for a newer GCC that supports `znver4`.
- The paper's STREAM test uses `-Ofast -march=znver3 -mcmodel=medium
  -DOFFSET=512`, `-fopenmp`, `OMP_PROC_BIND=SPREAD`, `OMP_NUM_THREADS=24`.

## Reference test platform

- 2x AMD EPYC 9654, 96 cores each, SMT enabled, 192 cores/384 threads.
- 24x 32 GB DDR5, **Memory Interleaving = Channel**, **4800 MT/s**.
- Kernel command line `mitigations=off`.
- Samsung SSD 983 DCT 960 GB.

## Candidate workloads

- Best for EPYC 9004: parallelized, memory- or IO-bound, "NUMA-friendly"
  workloads where each thread runs independently most of the time.
- For memory-bound workloads, the benefit is the high bandwidth per
  channel; for IO-bound, keep the device on the node local to the task.

## What the paper does not establish

- **No specific NPS mode recommendation.** It only describes NPS as a
  BIOS setting that changes the node count and distance table.
- **No deterministic performance/power mode guidance.** The
  "Deterministic Performance" / "Deterministic Power" BIOS modes and the
  CPPC/EPP fields are not discussed in this paper. The paper's
  `amd-pstate`-style EPP content is absent; the document assumes
  `acpi_cpufreq`. EPP guidance on this host is in `amd-pstate.md`.
- **Huge pages for KVM guests** (1 GB) are not in the fetched text; the
  paper's THP section covers anonymous THP, not KVM backing pages.

## Source document

- SUSE Best Practices, *Optimizing Linux for AMD EPYC 9004 Series
  Processors with SUSE Linux Enterprise 15 SP4*:
  <https://documentation.suse.com/sbp/tuning-performance/html/SBP-AMD-EPYC-4-SLES15SP4/index.html>
