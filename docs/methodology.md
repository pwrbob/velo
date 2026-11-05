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
