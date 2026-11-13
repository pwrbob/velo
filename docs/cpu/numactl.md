# numactl(8)

- **Source:** <https://www.man7.org/linux/man-pages/man8/numactl.8.html>
- **Archived:** 2026-11-06; upstream page generated 2026-09-09.
- **Copyright:** Copyright 2002, 2004 Andi Kleen, SuSE Labs; GNU GPL v2.
  This is an excerpt for offline reference.

## Synopsis

```sh
numactl [--all] [--balancing] [--interleave nodes]
        [--weighted-interleave nodes] [--preferred node]
        [--preferred-many nodes] [--membind nodes]
        [--cpunodebind nodes] [--physcpubind cpus]
        [--localalloc] [--] command {arguments ...}
numactl --show
numactl --hardware
```

The policy is set for `command` and inherited by all of its children.
`numactl` runs the command directly, not through a shell; use
`sh -c '...'` when shell syntax is needed.

Nodes accept `N`, `N,N`, `N-N`, mixed forms, `all`, relative `+N` and
inverse `!N-N`. `--` separates `numactl` options from the command's own
options.

## Options that matter for benchmarking

| Option | Effect |
| --- | --- |
| `--cpunodebind=nodes`, `-N` | run only on CPUs of these nodes |
| `--physcpubind=cpus`, `-C` | run only on these logical CPUs |
| `--membind=nodes`, `-m` | allocate only from these nodes; fail if full |
| `--preferred=node`, `-p` | prefer one node, fall back by distance |
| `--preferred-many=nodes`, `-P` | prefer a set, fall back |
| `--interleave=nodes`, `-i` | round-robin pages across nodes |
| `--weighted-interleave=nodes`, `-w` | weighted page interleave |
| `--localalloc`, `-l` | local node, fall back |
| `--balancing`, `-b` | enable AutoNUMA for the process (with `--membind`) |
| `--show`, `-s` | print the current process policy |
| `--hardware`, `-H` | inventory: nodes, CPUs, memory, distances |

## Examples from the manual

```sh
numactl --physcpubind=+0-4,8-12 myapplic arguments
numactl --interleave=all bigdatabase arguments
numactl --cpunodebind=0 --membind=0,1 process
numactl --cpunodebind=0 --balancing --membind=0,1 process
numactl --preferred=1 numactl --show
```

## Notes

- Requires a NUMA-policy-aware kernel.
- Setting policy for a hugetlbfs file does not work (it cannot be
  extended by `truncate`).
- The old `--cpubind` (node numbers) is deprecated in favour of
  `--cpunodebind` and `--physcpubind`.
- `/sys/devices/system/node/node*/numastat` holds the hit/miss counters
  that `numastat` reads.
