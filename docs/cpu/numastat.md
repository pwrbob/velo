# Numa policy hit/miss statistics

- **Source:** <https://docs.kernel.org/admin-guide/numastat.html>
- **Archived:** 2026-11-06.
- **Copyright:** the kernel development community; excerpt for offline
  reference.

All counters in `/sys/devices/system/node/node*/numastat` are pages.
Huge pages have separate counters.

| Counter | Meaning |
| --- | --- |
| `numa_hit` | the process wanted this node and succeeded |
| `numa_miss` | the process wanted another node but got memory here |
| `numa_foreign` | the process wanted this node but got memory elsewhere |
| `local_node` | the CPU ran on this node and the allocation came from it |
| `other_node` | the CPU ran elsewhere; this node supplied the memory |
| `interleave_hit` | an interleave policy wanted this node and succeeded |

`numa_hit`, `numa_miss` and `numa_foreign` measure how well the
preferred node was honoured; `local_node` and `other_node` measure
CPU-local placement independently of policy.

Use `numastat` from the numactl package for readable output:

```sh
numastat                 # system-wide hit/miss table
numastat -m              # memory usage per node
numastat -p <pid>        # per-process placement
numastat -p <pid> -z     # include rows that are all zero
```

A benchmark that is bound correctly should show most accesses as
`numa_hit`/`local_node` for its node, and little `numa_foreign` or
`other_node`. A high `other_node` count with `--cpunodebind` usually
means the memory policy was not bound (first-touch allocated elsewhere)
or the process migrated.

On this server the per-node counters are in
`/sys/devices/system/node/node0..7/numastat`; `numastat -m` currently
shows about 96 GB per node.
