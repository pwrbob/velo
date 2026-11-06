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
  `velo` only.

## Runtime rules

- All state is under `<project>/.velo/`. Children receive `TMPDIR`,
  `HOME`, XDG and cache variables pointing inside that directory.
- Temporary files always get an explicit `dir=` under the workspace.
- A variant is `(source_commit, build_flags, env)`; the build cache key
  includes all three.
- A campaign is interleaved; never compare runs taken at different
  times without interleaving.
- A campaign refuses to start on a busy host. `--force` bypasses the
  check and is recorded in the environment snapshot.
- A verdict comes from `velo.analyze`; never from eyeballing numbers.
- The append-only logbooks are never edited or deleted.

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
