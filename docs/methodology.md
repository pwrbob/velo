# Methodology

Every verdict is produced by one statistical test and stored before it
is reported. Dashboards and reports render stored verdicts; they never
compute them.

## Micro rows

Rows with no input id are pooled: Welch's t-test over the per-repetition
samples of A and B (unequal variances, two-sided). Effect size is
Cohen's d with pooled standard deviation. The speedup is
`mean_a / mean_b`.

## Pipeline rows

Rows tagged with an input id are paired across inputs. Each shared input
contributes one observation, the log of its per-input speedup, and the
test is a one-sample t-test of those log-speedups against zero. This is
scale-invariant, unlike a paired t-test on raw times where the largest
input dominates. `n` counts inputs, so a pipeline comparison needs at
least three inputs to be meaningful.

## Power and the minimum detectable effect

Each comparison reports `mde_rel`: the smallest relative effect the
sample could have detected at the configured alpha and 80% power,
computed from the noncentral-t distribution. If a comparison is not
significant and `mde_rel` exceeds the row's target (default 1% for
micro, 5% for pipeline), the verdict is `underpowered`, not `no_diff`.
A null result requires adequate power.

## Fixtures

A fixture is a prepared artifact shared by every variant (`fixtures.rc`):
a factor base, a frozen input, a matrix. Its key hashes the command and
the declared inputs' contents, so it is built once and reused.

Two rules matter when the arms are different checkouts:

- a fixture is built by the first variant whose checkout contains its
  declared inputs, because not every variant can build every fixture
  (a Rust checkout has no C factor-base generator);
- `velo campaign --fixture-ref <ref> [--fixture-recipe R] [--fixture-repo P]`
  names a variant whose only job is producing fixtures. It is built,
  used for the fixtures, and never measured — which is what makes a
  campaign between two arms that cannot build their own fixture possible.

## Ladders and extrapolation

A pipeline campaign over inputs of increasing size is a ladder, and
`velo scaling` fits it: `ln T = a + b g(x) + d ln g(x)` per stage, where
`x` is the size and `g` comes from `--model` (`identity` for a power
law, or `module:function` for a project model, e.g. the L-function NFS
cost follows). The fit answers what a single input cannot: the slope
(how fast the stage grows), the stage mix at a size nobody ran, and the
fit's own error.

Two rules keep that honest:

- **the curvature term needs four points.** With one point per
  coefficient the fit interpolates its data exactly and extrapolates
  nonsense; below four rungs it is fitted without curvature.
- **read the leave-one-out column first.** It refits without the largest
  rung and predicts it. If that misses by tens of percent, the
  extrapolated shares are decoration, whatever the table says. A ladder
  of three nearby sizes extrapolated two size classes up routinely
  misses by 20-400%.

```sh
velo scaling --run 289 --size c60=60 --size c80=80 --size c90=90 \
    --model velo_scaling:nfs_l --target-size 220 \
    --stage-sum "filtering=duplicates1,duplicates2,purge,mergetask"
```

`--stage-sum name=a,b` rolls stages up into the report phase a decision
is actually about, and `--run` may be repeated to pool campaigns of the
same configuration.

## Verdicts

| Verdict | Condition |
| --- | --- |
| `b_faster` | p < alpha and B has the lower mean |
| `b_slower` | p < alpha and B has the higher mean |
| `no_diff` | p >= alpha and adequately powered |
| `underpowered` | p >= alpha and the MDE exceeds the target |
| `insufficient_data` | too few samples or degenerate variance |

A direction of `higher` on a metric inverts the faster/slower mapping:
the comparison works on the recorded value, and a higher value counts as
faster. (Keep directions consistent within a stage.)

## Decisions

| Decision | Rule |
| --- | --- |
| `accept` | verdict `b_faster` and the stage's regime satisfies the retention bar |
| `reject` | verdict `b_slower`, or a powered `no_diff` |
| `unresolved` | `underpowered`, or `b_faster` only below the retention bar |

`insufficient_data` is not recordable.

## Logbooks

`IMPROVEMENTS.md`, `NEGATIVE.md`, and `UNRESOLVED.md` are append-only.
`CANDIDATES.md` is a living backlog and is edited by hand. The tool only
ever appends.
