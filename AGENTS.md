# velo — working rules

`velo` is a self-contained benchmark harness. It builds two or more
variants of a project from git refs, runs them interleaved, compares
them with formal statistics, and records decisions.

## Repository rules

- Python 3.12, managed with `uv`. Always run commands through
  `uv run ...`; never use a system `python` or `pip`.
- Layout: `src/velo/` (package), `tests/` (pytest), `docs/`,
  `examples/`, `assets/`.
- 4-space indent, no tabs, 80 columns. Format with
  `uv run black --line-length 80 .` and lint with
  `uv run ruff check .`.
- Type hints on every function, argument and return value.
- Standard library first. `numpy` and `scipy` are allowed for
  statistics. Do not add dependencies without a strong reason.
- No global mutable state; use frozen dataclasses and dependency
  injection.
- `subprocess` only with argument lists, never `shell=True` on the
  host. The one exception is the container entry command, which is a
  single quoted shell string executed inside the container.
- Tests: `uv run pytest`. Never leave a failing test.
- Never write outside the project workspace at runtime. See
  `docs/self-containment.md`.
- Do not introduce references to other projects, other products, or
  another harness in code, tests, docs, or assets. The name space is
  `velo` only. `tests/test_no_brand_leak.py` checks names only against
  a local list (`BRAND_WORDS` or the gitignored `tests/.brand-words`);
  without one that test is skipped, so the rule is then unchecked.

## Runtime rules

- All state is under `<project>/.velo/`. Children receive `TMPDIR`,
  `HOME`, XDG and cache variables pointing inside that directory.
- Temporary files always get an explicit `dir=` under the workspace.
- A variant is `(source_commit, build_flags, env, source_repo)`; the
  build cache key includes all four plus the build-affecting manifest
  fields, and nothing else.
- A campaign is interleaved; never compare runs taken at different
  times without interleaving.
- A campaign refuses to start on a busy host. `--force` bypasses the
  check and is recorded in the environment snapshot.
- A verdict comes from `velo.analyze`; never from eyeballing numbers.
- The append-only logbooks are never edited or deleted.

### Workspace hygiene

- `.velo/` is generated runtime state. Never commit it; keep `.velo/` in
  `.gitignore`.
- Never edit, copy, or archive `.velo/` except through velo commands or an
  explicit user request. Durable decisions belong in `IMPROVEMENTS.md`,
  `NEGATIVE.md`, or `UNRESOLVED.md`, not in `.velo/`.
- After a campaign, run `velo clean --builds` to reclaim space.
  `velo clean --all` also removes `tmp`, `fixtures`, and `logs`; `bench.db`
  is retained. Use `--all` only when logs are disposable.
- Before building or archiving, verify `.velo` is ignored
  (`git check-ignore .velo`); never include it in a source archive or build
  context.
- Check disk usage with `velo doctor`; if `.velo` grows beyond a few GB,
  clean builds.

## CPU work

When a project under test runs on CPU, read `docs/cpu/README.md` before
proposing, reviewing or accepting a CPU optimization. It records this
server's topology (two EPYC 9654 packages, NPS4, eight NUMA nodes), the
NUMA/memory-policy playbook, huge pages, frequency control, profiling,
and compiler tuning. The files under `docs/cpu/` are transcriptions of
kernel, man-page, GCC, AMD and SUSE documents; their source URLs and
copyright notes are in each file. AMD's 58002 (HPC) and 58011 (BIOS and
workload) guides are the primary hardware/BIOS references, transcribed in
`docs/cpu/amd-58002-hpc-tuning.md` and
`docs/cpu/amd-58011-bios-workload-tuning.md`. The SUSE SLES 15 SP4 guide
is a supplementary OS-level source, transcribed in
`docs/cpu/suse-sles15sp4-epyc-9004.md`; it covers the governor, C-state,
NUMA, binding, THP, and mitigation advice for this generation.

Hardware vendor and model names are allowed in `docs/cpu/` because they
identify the machine being measured. Do not copy them into `velo` code,
tests, or other docs, and do not add a benchmark target's name here.

- Bind the campaign before it allocates: `numactl --physcpubind=...
  --membind=...` around the whole `velo` command; children inherit it.
  Record the binding in the campaign note.
- Keep NPS, SMT, governor, EPP, THP and AutoNUMA constant across A and B.
  If one changes, re-baseline and record it.
- The quiet-host check is host-wide; `--force` is for a deliberate
  shared-host run, not for a binding that leaves other nodes busy.
- Profile to name a mechanism; the campaign comparison remains the only
  verdict.

## GPU work

When a project under test runs on a GPU, extra rules apply. Do not propose,
review or accept a GPU optimization without having read
`docs/gpu/README.md`, then `docs/gpu/kernel-primer.md` and
`docs/gpu/xla-tuning-agents.md`. They are third-party transcriptions, the
author keeps copyright, and they are the reference we work from. Keep their
source and copyright headers, cite the section you used when you record a
decision, and do not copy the product names in them into `velo` code.

They are snapshots. With network access, re-check
<https://www.nabo.dev/blogs/kernel-primer/> and
<https://www.nabo.dev/blogs/xla-tuning-agents/> first, prefer the live page
where it differs, and record which version a decision came from. Without
network access, work from the snapshot and say so.

- State the speed of light for the stage first: `max(bytes / bandwidth,
  flops / throughput)` from the constants of the target accelerator. If a
  perfect kernel there cannot move the end-to-end number, optimize
  elsewhere and say so.
- Profile before and after. `jax.block_until_ready` around warmed calls,
  Nsight Systems for the timeline, Nsight Compute for counters. Measure
  without the profiler before claiming a win.
- Name the mechanism behind a GPU speedup (occupancy from fewer registers,
  coalescing, fusion, removed synchronization, less traffic per element).
  An unexplained speedup is an artifact until it reproduces.
- Check GPU utilization from a profiler, never from `nvidia-smi`
  `GPU-Util`.
- A GPU change must survive the same end-to-end bar as any other change;
  a faster kernel that costs registers, shared memory or extra preparation
  can lose overall.

## Benchmark bar

A performance claim is kept only when all of the following hold:

- Interleaved A/B sampling on one machine, image digest and build flags
  recorded.
- Welch's t-test (or the paired log-speedup test across inputs), with
  p < alpha, and Cohen's d reported.
- The stage of record is a `large`-regime row (when the project
  requires large-regime retention).
- The comparison is adequately powered: `mde_rel` at or below the row's
  target. A non-significant result that is underpowered is
  `underpowered`, not `no_diff`.
- Decisions are recorded; `unresolved` is not a rejection.

## Git

- Branch names: `feat/<topic>`, `fix/<topic>`, `docs/<topic>`.
- Imperative commit subjects under 72 columns; the body explains why.
- Never force-push.
