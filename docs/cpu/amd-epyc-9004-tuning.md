# AMD EPYC 9004 (Genoa) tuning notes

- **Primary source:** *AMD EPYC 9004 Series Processors Performance Tuning
  Guide for HPC*, <https://docs.amd.com/v/u/en-US/58002_amd-epyc-9004-tg-hpc.pdf>
  (AMD technical documentation; the PDF is the authority).
- **Archived:** 2026-11-06.
- **Copyright:** Advanced Micro Devices, Inc. This file is a working
  summary of the published guidance, cross-checked against the hardware
  on this server. It is not a relicense of AMD's document.

## The part in this server

Two **EPYC 9654** packages, 96 cores each, 192 physical cores, 384
threads with SMT2. Each package has 12 CCDs of 8 Zen 4 cores, 32 MB of
L3 per CCD (384 MB per package, 768 MB total), and 12 DDR5 channels.
The BIOS exposes **NPS4**, so each package is four NUMA nodes: 8 nodes
total, 24 cores and 96 MB of L3 per node, three memory channels per
node.

```
socket 0: nodes 0-3, physical cores 0-95,   SMT siblings 192-287
socket 1: nodes 4-7, physical cores 96-191, SMT siblings 288-383
```

Local distance is 10, same-socket remote is 12, cross-socket is 32.

## NUMA nodes per socket (NPS)

| Mode | Nodes per socket | Typical use |
| --- | --- | --- |
| NPS0 | 1 across both sockets, if the BIOS offers it | maximum capacity/interleave, poor locality |
| NPS1 | 1 | large shared-memory jobs, workloads with little locality |
| NPS2 | 2 | compromise: two 48-core nodes, 6 channels each |
| NPS4 | 4 | locality-sensitive work; what this server uses |

NPS4 gives each 24-core group its own memory channels and L3 slice; it
also makes placement mistakes more expensive. NPS1 hides some of that
complexity and can win for bandwidth-bound or pointer-chasing workloads
whose working set does not fit a node. The choice is a BIOS/reboot
change, not a runtime flag; record it with any result. Do not compare
numbers taken under different NPS settings.

## SMT

SMT2 is enabled here. SMT adds throughput for independent threads but
shares L1/L2 and execution resources, so it can hurt cache-sensitive or
latency-sensitive code. For a controlled benchmark:

- pin to **physical** cores (`0-23` on node 0) when measuring per-core
  performance;
- use both siblings (`0-23,192-215`) only when the production workload
  will also use them;
- keep sibling threads on the same node; on this server CPU `n` and
  `n+192` are siblings and share a core.

## Memory and BIOS settings that matter

- **Channel interleaving on, all channels populated.** A missing DIMM
  changes the bandwidth of a whole node. SUSE's reference platform used
  BIOS **Memory Interleaving = Channel** with **4800 MT/s** DDR5; record
  both when you compare against a published number.
- **Deterministic Performance / Deterministic Power.** Performance keeps
  frequencies steadier under load; Power trades some of that for
  efficiency. Pick one and keep it for the whole experiment.
- **cTDP / Package Power Limit.** A cap below the default changes the
  sustained frequency; record the setting.
- **CPPC and CPPC Preferred Cores.** Enable where the OS uses
  `amd-pstate`; preferred cores let the scheduler use the best bins.
  This server currently runs `acpi-cpufreq`, not `amd-pstate`.
- **Global C-state Control.** Deep C-states save power but add wake-up
  latency; latency-sensitive benchmarks often disable them. Record
  whichever state is used.
- **x2APIC on**, **IOMMU as required**, **TSME/SMEE** only if the threat
  model requires it; memory encryption has a performance cost.
- **DRAM scrub / patrol scrub** can add background memory traffic; if it
  is disabled for a campaign, record it and restore it afterwards.

## Operating system

- **Frequency:** `amd-pstate` + `schedutil` (or `performance` for a fixed
  frequency) is the modern path; this server uses `acpi-cpufreq` with
  `schedutil` and boost enabled. Do not change governors mid-campaign.
- **EPP:** on `amd-pstate`, lower EPP values bias toward performance.
  There is no EPP file on the current `acpi-cpufreq` path.
- **AutoNUMA:** enabled here (`numa_balancing=1`). The kernel docs note
  that if a workload is already bound to nodes, automatic balancing
  should be disabled. For a bound A/B benchmark, either disable it for
  the campaign (operator action, recorded) or leave it on and rely on
  interleaved sampling; do not mix.
- **Huge pages:** see `transparent-hugepages.md`; the server is
  `madvise`-only for anonymous THP, 2 MB PMD.
- **IRQ affinity:** pin NIC/storage interrupts away from the cores under
  test when measuring I/O-heavy code; `irqbalance` can move them.
- **CPU isolation:** `isolcpus`, `nohz_full`, `rcu_nocbs` reduce OS
  noise on dedicated benchmark cores, but they are boot-time changes and
  must be recorded. The same applies to `systemd` CPU affinity.

### SLES 15 SP4 host settings

SUSE's *Optimizing Linux for AMD EPYC 9004 with SLES 15 SP4* is the
best source for the host-level settings; the full transcription is in
[suse-sles15sp4-epyc-9004.md](suse-sles15sp4-epyc-9004.md). The two
settings that matter for a latency-sensitive campaign:

- **Governor to `performance`** so the CPU uses the highest frequency as
  soon as it is active: `cpupower frequency-set -g performance`.
- **C-state limit:** `processor.max_cstate=2` on the kernel command line.
  The paper says C2 is the best overall state on EPYC 9004; with SMT,
  set the idle state on both siblings.

The paper does not recommend a specific NPS mode, and it does not
discuss deterministic performance/power modes or CPPC/EPP. Those are
BIOS/OS choices covered by the AMD and `amd-pstate` sources; record
whatever you choose.

## A practical recipe for this server

```sh
# one NUMA node, physical cores only, memory bound to the same node
numactl --physcpubind=0-23 --membind=0 -- ./workload

# one socket (four nodes), local memory on those nodes
numactl --cpunodebind=0-3 --membind=0-3 -- ./workload

# one worker per node, each local; use 8 processes for the full machine
for n in 0 1 2 3 4 5 6 7; do
  numactl --physcpubind=$((24*n))-$((24*n+23)) --membind=$n -- ./worker &
done

# bandwidth-bound across the whole machine
numactl --interleave=all -- ./stream-like-workload
```

Warm up, then measure. Check placement before trusting the number:

```sh
numactl --show
numastat -p <pid>
grep -E 'N[0-7]=' /proc/<pid>/numa_maps | head
```

A correct local binding shows `numa_hit`/`local_node` on the target node
and little `numa_foreign`/`other_node`. High `other_node` means the
thread ran on one node while the pages came from another: check the
binding order and first touch.

## Source documents

- AMD EPYC 9004 Series Processors Performance Tuning Guide for HPC:
  <https://docs.amd.com/v/u/en-US/58002_amd-epyc-9004-tg-hpc.pdf>
- SUSE, *Optimizing Linux for AMD EPYC 9004 Series Processors with SUSE
  Linux Enterprise 15 SP4*:
  <https://documentation.suse.com/sbp/tuning-performance/html/SBP-AMD-EPYC-4-SLES15SP4/index.html>
  (transcribed in [suse-sles15sp4-epyc-9004.md](suse-sles15sp4-epyc-9004.md)).
- This server's `/sys/devices/system/node/*/distance`,
  `numactl --hardware`, `lscpu`, and the CPU flags in `/proc/cpuinfo`
  were used to verify the topology above.
