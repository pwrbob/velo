# Concepts

## The idea

Optimization is an experiment, not an opinion. `velo` makes the
experiment cheap to run and hard to fool:

1. Pick two (or more) git refs of the same project.
2. Build each into its own tree under `.velo/build/`.
3. Run the benchmark suite over them in interleaved rounds, so slow
   drift (thermal, background load) lands on both variants.
4. Compare per-stage samples with Welch's t-test, or with a paired
   log-speedup test when inputs differ in size.
5. Report the speedup, the effect size, and the smallest effect the
   sample could have detected.
6. Map the verdict to a decision and append it to a logbook.

## Vocabulary

| Term | Meaning |
| --- | --- |
| **Project** | A checkout containing `velo.toml`. |
| **Variant** | `(source_commit, label, build_flags, env, source_repo, recipe)`. |
| **Build key** | Stable id of a variant's build tree. |
| **Stage** | The thing a sample measures (usually one suite row). |
| **Input** | A named, versioned payload for pipeline runs. |
| **Metric** | What a sample records: wall, cpu, rss, or a regex match. |
| **Regime** | `small` or `large`; a tag on a row. |
| **Guard** | A row that must not regress, even if the experiment targets elsewhere. |
| **Campaign** | One interleaved execution over a suite. |
| **Comparison** | The statistics of one stage between two runs. |
| **Decision** | `accept`, `reject`, or `unresolved`. |

## The two wheels

A campaign has two arms that must see the same machine state. That is
why `velo` interleaves them instead of running all of A and then all of
B: the wheels turn together, round after round. Each round is a pedal
stroke; the answer is the average of the strokes.

## Builds and build keys

A variant is built from a git ref of a checkout, into
`.velo/build/<key>/`. The key hashes the commit, the build flags, the
variant environment, the checkout, and the manifest fields that shape a
build (build mode, image, commands, flags, run image and templates).
Editing an unrelated part of the manifest — a policy threshold, a
preflight limit — does not invalidate existing trees.

Build trees are extracted with `git archive`; ignored paths are excluded.
Never track `.velo/`: a tracked state directory is copied into every build
tree and grows recursively.

A variant may name its own checkout (`--repo-a`, `--repo-b`,
`--repo-c`), so one campaign can compare two refs that live in different
repositories, for example a C implementation and its rewrite. It may
also name a build recipe (`--recipe-a`, `--recipe-b`, `--recipe-c`,
declared under `[build.recipes]`), because two checkouts often do not
share a build system: the key then hashes the recipe in use rather than
the default one.

## Lifecycle

```
velo.toml + suite.rc
        │
        ▼
   build refs ──► .velo/build/<key>/
        │
        ▼
 interleaved rounds ──► .velo/bench.db (runs, samples)
        │
        ▼
   analyze compare ──► benchmark_comparisons
        │
        ▼
      policy ──► benchmark_decisions ──► IMPROVEMENTS.md / NEGATIVE.md /
                                        UNRESOLVED.md
```

## What a decision means

- **accept** — the variant is a significant speedup and the evidence
  meets the project's retention bar.
- **reject** — the variant is slower, or is a powered `no_diff` (the
  change does not help).
- **unresolved** — the effect is real but only visible at small regime,
  or the comparison is underpowered. Keep the idea open with a
  projection; do not claim a win.
