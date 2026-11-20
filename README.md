# velo

```
        __o           measure. tune. ship faster.
      _ `\<,
     (*)/ (*)
```

`velo` is a benchmark harness for people who optimize code. It treats a
change as an experiment: the baseline and the variant are built from git
refs, run interleaved on the same machine, compared with formal
statistics, and recorded as a decision in an append-only logbook.

Everything it produces lives inside the project that uses it, under a
single `.velo/` directory. Nothing is installed on the host, nothing is
written to `/tmp`, and the tool never guesses which container is
"important" — you tell it.

`.velo/` is generated state; keep it out of git. Run `velo clean --builds`
after campaigns to reclaim space.

## Concepts

- **Project** — a checkout with a `velo.toml` manifest.
- **Variant** — a source commit plus build flags and environment. Two
  variants can share a commit.
- **Suite** — a `suite.rc` file of benchmark rows (binary, arguments,
  tags). A row's arguments may use `@SRC@`, `@BUILD@`, `@THREADS@`,
  `@SCRATCH@`, `@FIXTURE:<name>@`, `@INPUT:<id>@` and `@ENV:<name>@`;
  `@SCRATCH@` is the writable scratch directory of the workspace, which
  is the only such token that is correct in local and container mode
  alike. See `docs/profile.md`.
- **Campaign** — one interleaved A/B (or A/B/C) run over a suite.
- **Comparison** — the statistics of one stage: sample counts, means,
  speedup, Welch p-value, Cohen's d, minimum detectable effect, verdict.
- **Decision** — what the project does with a verdict: `accept`,
  `reject`, or `unresolved`. Decisions are written to append-only
  files, not edited in place.

## Quick start

```sh
uv sync
uv run velo doctor --manifest examples/cbench/velo.toml
uv run velo campaign --manifest examples/cbench/velo.toml \
    --suite suite.rc --ref-a HEAD --ref-b HEAD --rounds 2 --reps 2
uv run velo report --manifest examples/cbench/velo.toml \
    --run-a 1 --run-b 2
```

Campaigns refuse to start on a busy host (forbidden containers or CPU
above the configured limit); pass `--force` to override deliberately.

The demos build with the local toolchain and need no Docker. They use
the velo checkout itself as their source repository, so run them after
the first commit. Container mode is available when a project wants the
exact image recorded with the run.

## Use cases

`velo` is a harness, not a benchmark. The same project, manifest, and
suite can be pointed at different things:

- **A microbenchmark.** A row in `suite.rc` that runs one binary and
  measures its wall time. The default `[metrics]` table covers it.
- **A pipeline.** A command that runs several stages, with a custom
  extractor that reports per-phase seconds. The `pipeline` command runs
  the pipeline and compares the stage timings.
- **A build target.** A CMake project that builds a set of targets
  (`@TARGETS@`), so the build and the run only cover what the suite
  needs.
- **A custom metric.** A plugin that parses a regex, or a custom parser
  that returns a number. See `docs/plugins.md` for the entry points.
- **A GPU workload.** A container or local run with a GPU spec, and the
  GPU references in `docs/gpu/` for the profiling work.

The manifest is the only thing that changes; the engine, the
statistics, and the policy are the same.

## Documentation

- `docs/concepts.md` — vocabulary and the campaign lifecycle.
- `docs/profile.md` — the `velo.toml` reference.
- `docs/plugins.md` — entry points for custom metrics, phases, builds,
  fixtures, and probes.
- `docs/methodology.md` — statistics, underpowered runs, logbooks.
- `docs/self-containment.md` — the workspace rules.
- `docs/gpu/` — offline copies of the GPU kernel and profiling references
  we work from; start at `docs/gpu/README.md` before optimizing GPU code.
- `docs/cpu/` — CPU references for this server: EPYC/NPS topology, NUMA
  binding, huge pages, frequency, profiling, and compiler tuning; start
  at `docs/cpu/README.md` before optimizing CPU code.

## License

MIT. See `LICENSE`.
