"""Project a stage speedup onto a whole program's wall time.

A pipeline campaign measures per-stage cost at several inputs, and a
comparison measures one stage's speedup. ``project`` multiplies the two:
if a stage is a fraction ``s`` of the run and it gets ``k`` times faster,
the whole run gets ``1 / (s/k + 1 - s)`` times faster. That is Amdahl's
law with the shares measured on this machine, which is the only honest
way to answer "is this worth shipping" for a kernel that the whole-run
row cannot resolve.

The shares come from one input of the campaign (by default the largest,
where the asymptotic mix is closest) or from the mean across inputs. The
result is stored as a projection, so a decision recorded as
``unresolved`` can point at the number that justifies keeping or
dropping it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from velo.store import Store

logger = logging.getLogger(__name__)

TOTAL_STAGE = "total"


class ProjectionError(ValueError):
    """Raised when a projection cannot be computed from the store."""


@dataclass(frozen=True)
class Projection:
    """One Amdahl projection.

    Attributes:
        stage: Stage whose speedup was measured.
        speedup: Its measured speedup (mean baseline / mean variant).
        share: Its share of the whole run, in [0, 1].
        projected_speedup: Whole-run speedup the change would buy.
        shares_input: Input the shares were measured at, or None when
            averaged over inputs.
        shares: All stage shares used, by stage name.
    """

    stage: str
    speedup: float
    share: float
    projected_speedup: float
    shares_input: str | None
    shares: dict[str, float]


def stage_shares(
    store: Store, run_id: int, *, input_id: str | None = None
) -> tuple[dict[str, float], str | None]:
    """Cost share of every stage of a pipeline run.

    Args:
        store: Benchmark store.
        run_id: Pipeline run to read.
        input_id: Input to measure at; None picks the largest input id
            (the lexicographically last label, which is how size ladders
            are named) unless the run has a single input.

    Returns:
        (shares by stage, the input the shares came from or None).

    Raises:
        ProjectionError: When the run has no usable samples.
    """
    rows = store.conn.execute(
        "SELECT input_id, stage, avg(value) AS mean FROM benchmark_samples"
        " WHERE run_id = ? AND exit_status = 0 GROUP BY input_id, stage",
        (run_id,),
    ).fetchall()
    if not rows:
        raise ProjectionError(f"run {run_id} has no successful samples")
    by_input: dict[str | None, dict[str, float]] = {}
    for row in rows:
        by_input.setdefault(row["input_id"], {})[str(row["stage"])] = float(
            row["mean"]
        )
    chosen = input_id
    if chosen is None:
        labels = sorted(key for key in by_input if key is not None)
        chosen = labels[-1] if labels else None
    if chosen is not None and chosen not in by_input:
        raise ProjectionError(
            f"run {run_id} has no samples for input {chosen!r};"
            f" available: {sorted(str(k) for k in by_input if k)}"
        )
    stages = dict(by_input.get(chosen, {}))
    total = stages.pop(TOTAL_STAGE, None)
    if total is None:
        total = sum(stages.values())
    if total <= 0:
        raise ProjectionError(f"run {run_id}: stage costs sum to zero")
    shares = {name: value / total for name, value in sorted(stages.items())}
    return shares, chosen


def amdahl(share: float, speedup: float) -> float:
    """Whole-run speedup for a stage of ``share`` getting ``speedup``."""
    if not 0.0 < share <= 1.0:
        raise ProjectionError(f"share must be in (0, 1], got {share}")
    if speedup <= 0.0:
        raise ProjectionError(f"speedup must be positive, got {speedup}")
    return 1.0 / (share / speedup + (1.0 - share))


def project_comparison(
    store: Store,
    run_a: int,
    run_b: int,
    *,
    stage: str,
    speedup: float | None = None,
    shares_input: str | None = None,
) -> Projection:
    """Project one stage's speedup onto the whole run.

    Args:
        store: Benchmark store.
        run_a: Baseline run id.
        run_b: Variant run id.
        stage: Stage whose speedup is measured.
        speedup: Override the measured speedup (for a kernel number that
            the whole-run row cannot resolve).
        shares_input: Input to measure the shares at; None means the
            largest.

    Returns:
        The projection.

    Raises:
        ProjectionError: When the comparison or the shares are missing.
    """
    row = store.fetch_comparison(run_a, run_b, stage)
    if row is None:
        raise ProjectionError(
            f"no comparison for ({run_a}, {run_b}, {stage});"
            " run 'velo compare' first"
        )
    measured = float(row["speedup"])
    used = measured if speedup is None else speedup
    shares, chosen = stage_shares(store, run_a, input_id=shares_input)
    if stage not in shares:
        raise ProjectionError(
            f"stage {stage!r} is not a pipeline stage of run {run_a};"
            f" available: {sorted(shares)}"
        )
    return Projection(
        stage=stage,
        speedup=used,
        share=shares[stage],
        projected_speedup=amdahl(shares[stage], used),
        shares_input=chosen,
        shares=shares,
    )


def persist(store: Store, projection: Projection, comparison_id: int) -> int:
    """Store a projection and return its id."""
    details: dict[str, Any] = {
        "stage": projection.stage,
        "stage_speedup": projection.speedup,
        "stage_share": projection.share,
        "shares_input": projection.shares_input,
    }
    return store.insert_projection(
        method="amdahl",
        projected_speedup=projection.projected_speedup,
        phase_shares=projection.shares,
        details=details,
        comparison_id=comparison_id,
    )


def describe(projection: Projection) -> str:
    """One-line human summary of a projection."""
    where = (
        f"input {projection.shares_input}"
        if projection.shares_input
        else "all inputs"
    )
    return (
        f"{projection.stage}: {projection.speedup:.4g}x on"
        f" {projection.share * 100:.2f}% of the run ({where})"
        f" -> {projection.projected_speedup:.4g}x whole run"
    )
