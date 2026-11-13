# Linux NUMA memory policy

- **Source:** <https://docs.kernel.org/admin-guide/mm/numa_memory_policy.html>
- **Archived:** 2026-11-06, transcribed from the kernel documentation
  (kernel 7.4.0-rc2 tree at the time of the fetch; this server runs 6.8).
- **Copyright:** the kernel development community. This is an excerpt for
  offline reference, not a relicense.

## Why policy exists

Memory policy decides **from which NUMA node** the kernel allocates
memory. It is separate from cpusets: a cpuset is an administrative
restriction, a policy is a per-task or per-mapping choice. When both
apply, the cpuset wins.

Scope, from broadest to narrowest:

| Scope | Set by | Notes |
| --- | --- | --- |
| System default | kernel | local allocation once the system is up |
| Task/process | `set_mempolicy(2)`, inherited across fork and exec | applies to new pages only |
| VMA | `mbind(2)` on an address range | anonymous pages only; inherited across fork, not exec |
| Shared object | `mbind(2)` on shared memory | all tasks mapping the object share it |

A task policy applies to the thread that installs it and to threads it
creates later; existing sibling threads keep their policy. Pages
already faulted in stay where they were allocated unless migrated.

## Modes

| Mode | Meaning |
| --- | --- |
| `MPOL_DEFAULT` | fall back to the next scope; the system default is local allocation |
| `MPOL_BIND` | allocate only from the given nodes; closest node with free memory is chosen |
| `MPOL_PREFERRED` | try one node first, then fall back by increasing distance |
| `MPOL_INTERLEAVE` | round-robin pages across the given nodes |
| `MPOL_PREFERRED_MANY` | preferred set, fallback to any node under pressure |
| `MPOL_WEIGHTED_INTERLEAVE` | interleave by weights in `/sys/kernel/mm/mempolicy/weighted_interleave/` |

Optional flags: `MPOL_F_STATIC_NODES` (do not remap when the allowed set
changes) and `MPOL_F_RELATIVE_NODES` (interpret the nodemask relative to
the cpuset's allowed set). `MPOL_F_LOCAL` makes a preferred policy behave
like local allocation.

Interleave for anonymous memory indexes nodes by the faulting page
offset modulo the number of nodes; for page cache it uses a per-task
counter.

## Working with the policy

`numactl(8)` wraps `set_mempolicy` and `mbind` for a command and its
children. Useful forms:

```sh
numactl --hardware                 # topology, node sizes, distances
numactl --show                     # this process's policy
numactl --cpunodebind=0 --membind=0 -- ./bench
numactl --physcpubind=0-23 --membind=0 -- ./bench
numactl --interleave=all -- ./bandwidth-bound
numactl --preferred=0 -- ./bench
numactl --balancing --membind=0 -- ./long-lived
```

`--membind` fails allocation when the node set is full; `--preferred`
falls back. `--balancing` enables the kernel's automatic NUMA migration
for the process (useful with `--membind` for long-lived processes; less
deterministic than explicit binding for a benchmark).

## What matters when measuring

1. **First touch decides placement by default.** Bind the thread before
   allocating its data, or use `numactl --membind` so the allocation
   starts on the intended node.
2. **Local vs remote is not a small effect.** On this server the
   same-socket distance is 12 and cross-socket is 32 (local is 10).
3. **A process is not a thread.** Put the policy on the process before
   creating threads, or install it per thread. Existing threads are not
   changed by a later `set_mempolicy`.
4. **AutoNUMA is on** here (`/proc/sys/kernel/numa_balancing` = 1). It
   can move pages during a run. For repeatable A/B numbers, explicit
   binding is easier to reason about; if you leave AutoNUMA on, record
   it and rely on interleaved sampling.
5. **Check the result.** `numastat -p <pid>` and `/proc/<pid>/numa_maps`
   show whether the policy actually took effect.
