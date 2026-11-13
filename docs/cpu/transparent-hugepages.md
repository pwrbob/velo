# Transparent huge pages

- **Source:** <https://docs.kernel.org/admin-guide/mm/transhuge.html>
- **Archived:** 2026-11-06.
- **Copyright:** the kernel development community; excerpt for offline
  reference.

## Why they help

THP backs virtual memory with larger pages without reserving hugetlbfs
pages. Two effects matter:

1. A 2 MB region takes one fault instead of 512; this only matters on
   first touch.
2. TLB misses are cheaper and one TLB entry covers much more memory;
   this affects every later access.

Multi-size THP (mTHP) also allows 16 KB, 32 KB, 64 KB, ... blocks that
are PTE-mapped, reducing faults without the latency of a full 2 MB
allocation.

## Controls

Top-level anonymous policy:

```sh
cat /sys/kernel/mm/transparent_hugepage/enabled
echo always  > /sys/kernel/mm/transparent_hugepage/enabled
echo madvise > /sys/kernel/mm/transparent_hugepage/enabled
echo never   > /sys/kernel/mm/transparent_hugepage/enabled
```

Per-size controls live in
`/sys/kernel/mm/transparent_hugepage/hugepages-<size>kB/enabled`
(`always`, `madvise`, `never`, `inherit`). `defrag` accepts `always`,
`defer`, `defer+madvise`, `madvise`, `never`. `madvise` is the default
for anonymous THP on many kernels.

Applications can request huge pages for a range:

```c
madvise(addr, len, MADV_HUGEPAGE);
madvise(addr, len, MADV_COLLAPSE);   /* synchronous collapse, ignores
                                        the global "never" for PMD THP */
```

`MADV_COLLAPSE` can still produce PMD THP when all global controls are
`never`; `never` is not an absolute off switch for that call.
`prctl(PR_SET_THP_DISABLE, ...)` controls THP per process.

## This server (2026-11-06)

```text
/sys/kernel/mm/transparent_hugepage/enabled : always [madvise] never
/sys/kernel/mm/transparent_hugepage/defrag  : always defer defer+madvise [madvise] never
/sys/kernel/mm/transparent_hugepage/shmem_enabled : always within_size advise [never] deny force
hpage_pmd_size : 2097152
```

So anonymous THP is available only inside `MADV_HUGEPAGE` ranges, defrag
is `madvise`, and shmem THP is off. A large heap that never calls
`madvise` gets 4 KB pages.

## What to do

- For a large, long-lived heap, interpose `madvise(MADV_HUGEPAGE)` on
  the hot region, or set `enabled=always` for a campaign and record it.
- `MADV_HUGEPAGE` plus `defrag=madvise` can stall on allocation; warm
  up and measure after the region is populated.
- `posix_memalign` to the hugepage size makes immediate PMD mapping more
  likely.
- Monitor `AnonHugePages` in `/proc/meminfo`, `/proc/<pid>/smaps`, and
  the `thp_*` counters in `/proc/vmstat`.
- Changing the global mode only affects future mappings; restart the
  workload.

## Interaction with NUMA

THP does not bypass memory policy: a huge page comes from the node the
policy selects. Bind the thread before the first touch, as with base
pages. Splitting a THP under pressure can also change placement and
latency, which is one reason to keep the working set inside a node.
