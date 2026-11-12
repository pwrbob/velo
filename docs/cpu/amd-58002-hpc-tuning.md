# AMD EPYC 9004 HPC tuning guide (58002)

- **Source:** *High Performance Computing (HPC) Tuning Guide for AMD
  EPYC 9004 Series Processors*, AMD publication 58002, revision 1.7.
- **Archived:** 2026-11-06 from the Internet Archive copy of
  `https://www.amd.com/content/dam/amd/en/documents/epyc-technical-docs/tuning-guides/58002_amd-epyc-9004-tg-hpc.pdf`.
- **Copyright:** Advanced Micro Devices, Inc. This is a condensed
  transcription of the sections relevant to CPU benchmarking, not a
  relicense. The PDF is authoritative; check the live AMD document where
  it differs.

## NUMA topology and NPS

AMD EPYC 9004 uses NUMA: resources in the same node have uniform
latency; crossing nodes increases latency. The **Nodes Per Socket (NPS)**
BIOS setting controls how many NUMA domains each socket exposes and how
the memory channels are interleaved:

| NPS | Nodes/socket | Interleave | Notes |
| --- | --- | --- | --- |
| 0 | 1 across both sockets | all channels, both sockets | not recommended |
| 1 | 1 | all channels of the socket | default for most workloads |
| 2 | 2 | 6 channels per node | |
| 4 | 4 | 3 channels per node | recommended for HPC and highly parallel workloads |

At NPS4 each quadrant has 3 CCDs, 3 UMCs and one I/O hub; the closest
core-memory-I/O distance is inside the quadrant, the furthest is the
cross-diagonal quadrant (or the other socket). The NPS setting also
determines the channel interleave; the number of channels per node falls
as NPS rises.

The **LLC as NUMA** BIOS option maps each shared L3/CCX to its own NUMA
node. A 12-CCD socket can expose up to 12 nodes. It overrides the node
count from NPS but not the memory interleaving granularity.

AMD's explicit warning: if software needs the NUMA topology or core
enumeration, use documented OS APIs and commands. Do not rely on APIC ID
or CCX ordering assumptions.

## SMT

SMT gives each core two threads. AMD's HPC guidance: many HPC workloads
disable SMT; if the workload is not compute-bound, test whether it helps.
`hwloc-ls` lists the CPU IDs per thread. If the OS lacks x2APIC support
for more than 384 threads, disable SMT on a dual 96-core system.

## C-states and power

- **Core C-states: leave enabled.** If a latency problem is identified,
  disable C2 from the OS command line.
- **Data Fabric C-states: disable for HPC** to remove the latency of
  leaving a lower fabric state. This does not matter if core C2 is
  already disabled in the OS.
- **Core Performance Boost** can be toggled from the OS only if it was
  enabled in the BIOS at boot.
- **Memory speed AUTO** trains to the DIMM/population; lowering it saves
  power and can give boost headroom to non-memory-bound work.
- AMD also recommends `iommu=pt` as a kernel boot parameter.

## Transparent huge pages and explicit huge pages

- If THP is not required, disable it:
  ```sh
  echo never > /sys/kernel/mm/transparent_hugepage/enabled
  echo never > /sys/kernel/mm/transparent_hugepage/defrag
  ```
- If the application supports explicit huge pages, reserve them at boot
  and run with `hugectl`. Example for 240 GB of 2 MB pages:
  ```sh
  echo 3 > /proc/sys/vm/drop_caches
  echo 1 > /proc/sys/vm/compact_memory
  echo $((240 * 1024 / 2)) > /proc/sys/vm/nr_hugepages
  hugectl --force-preload --heap mybinary.bin
  ```
  The advantage over THP is that the code warns when it cannot get the
  pages it requires.

## NUMA balancing

The OS NUMA-balancing feature scans memory and migrates pages toward the
cores accessing them. It costs overhead because the OS second-guesses
your placement, but it can help when locality is very poor. **Most HPC
applications benefit from disabling it**; AMD notes STREAM runs slower
with it enabled. Disable with:

```sh
echo 0 > /proc/sys/kernel/numa_balancing
```

This is a statement about *automatic balancing*, not about NUMA itself.
The HPC model is explicit placement: pin threads and memory to nodes,
then turn off the kernel's rebalancing.

## Other settings

- **Memory interleaving:** AMD strongly recommends leaving it enabled;
  the NPS setting still determines the node layout.
- **TSME (Transparent Secure Memory Encryption):** off for HPC unless
  the threat model requires it.
- **Spectre/Meltdown:** AMD EPYC is not affected by Meltdown; Spectre
  v1/v2 patches cost a few percent. Do not disable them on connected
  nodes; isolated compute nodes are an operator decision.
- **Randomize_va_space:** can be disabled for benchmarking, but it is a
  security feature; record the change.

## Source

- AMD, *High Performance Computing (HPC) Tuning Guide for AMD EPYC 9004
  Series Processors*, publication 58002, revision 1.7.
