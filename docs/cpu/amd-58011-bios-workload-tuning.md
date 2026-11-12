# AMD EPYC 9004 BIOS and workload tuning guide (58011)

- **Source:** *BIOS and Workload Tuning Guide for AMD EPYC 9004
  Processors*, AMD publication 58011, revision 1.3.
- **Archived:** 2026-11-06 from the Internet Archive copy of
  `https://www.amd.com/content/dam/amd/en/documents/epyc-technical-docs/tuning-guides/58011-epyc-9004-tg-bios-and-workload.pdf`.
- **Copyright:** Advanced Micro Devices, Inc. This is a condensed
  transcription of the settings relevant to CPU benchmarking, not a
  relicense. The PDF is authoritative.

## SMT

AMD's BIOS guide is more direct than the HPC guide: enabling SMT has
"neutral to negative performance impacts on some workloads, especially
HPC", and application licenses may count hardware threads. "It may
therefore be best to disable SMT" on EPYC 9004. Also disable SMT if the
OS lacks x2APIC support for more than 384 threads on a dual 96-core
system.

## Cache prefetchers

L1/L2 stream and stride prefetchers are enabled by default. Most
workloads benefit, but memory-bandwidth-saturating workloads may do
better with some or all disabled. Evaluate them for the workload.

## C-states

- **Global C-State Control:** leave enabled. Disabling it restricts the
  cores to C0/C1 and AMD "strongly recommends not disabling" it except
  for debugging.
- **DF C-states:** for low-latency or low-jitter workloads, consider
  disabling Data Fabric C-states; this does not matter if core C2 is
  already disabled in the OS.

## Power and determinism

| Setting | Options | Meaning |
| --- | --- | --- |
| Power Profile Selection | Auto/0 high performance, 1 efficiency, 2 maximum I/O | platform power policy |
| Determinism Control | Auto, Manual | Auto uses default determinism |
| Determinism Enable | Auto (Performance), 1 (Power) | performance vs power determinism |
| TDP Control / TDP | Auto / 85-400 W | configurable TDP |
| PPT Control / PPT | Auto / 85-400 W | configurable package power |
| CPPC | Auto/Enabled, Disabled | allow the OS to make CPPC performance/power requests |

These are the "deterministic performance/power" knobs. Pick one and keep
it for the whole experiment; record it.

## NUMA and memory

- **NPS:** NPS1 is the default and recommended for most workloads; NPS4
  is recommended for HPC and highly parallel workloads; NPS0 is not
  recommended. NPS2/NPS4 may not be available on some OPNs or memory
  populations.
- **L3 Cache as NUMA Domain:** disabled by default. Enabling it reports
  each L3 as a NUMA domain and overrides the NPS node count, but not the
  memory interleaving. For dual-socket systems, a remote-socket distance
  of at least 32 may improve lightly-threaded scheduling; less than 32
  may improve heavily-threaded scheduling. If the workload spans two
  sockets, use < 32; if it fits one socket, use 32.
- **Memory Target Speed:** Auto takes the maximum from SPD and platform;
  3200-5600 MT/s can be set explicitly. Lower speed saves memory
  controller power and can boost elsewhere.
- **Memory Interleaving:** Auto/Enable. AMD strongly recommends not
  disabling it; NPS is honored regardless.

## Infinity Fabric

- **xGMI link speed:** lowering it reduces cross-socket bandwidth and
  raises cross-socket latency, but saves uncore power that can go to core
  frequency or efficiency. Options depend on the OEM platform.

## Source

- AMD, *BIOS and Workload Tuning Guide for AMD EPYC 9004 Processors*,
  publication 58011, revision 1.3.
