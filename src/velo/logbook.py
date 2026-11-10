"""Append-only logbooks.

Entries are appended, never edited or deleted. A negative result is as
valuable as a positive one.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

from velo import policy
from velo.config import Config
from velo.model import Comparison, Verdict
from velo.store import Store, comparison_from_row

logger = logging.getLogger(__name__)


def _entry(
    title: str,
    commit_a: str,
    commit_b: str,
    stage: str,
    comparison: Comparison,
    note: str,
    *,
    t_label: str = "Welch",
    regime: str | None = None,
    reachability: str | None = None,
    projection: str | None = None,
    decision: str | None = None,
) -> str:
    p = f"{comparison.p_value:.4g}" if comparison.p_value is not None else "n/a"
    mde = (
        f"{comparison.mde_rel:.3g}" if comparison.mde_rel is not None else "n/a"
    )
    date = datetime.now(UTC).date().isoformat()
    lines = (
        f"## {date}: {title}\n\n"
        f"- baseline `{commit_a}` vs variant `{commit_b}`, stage"
        f" `{stage}`" + (f" (regime: {regime})" if regime else "") + "\n"
        f"  n = {comparison.n_a}/{comparison.n_b}, mean"
        f" {comparison.mean_a:.6g} -> {comparison.mean_b:.6g},"
        f" speedup {comparison.speedup:.4g}\n"
        f"  {t_label} p = {p}, Cohen's d = {comparison.cohens_d:.4g},"
        f" mde_rel = {mde}, alpha = {comparison.alpha}, verdict:"
        f" {comparison.verdict}\n"
    )
    if decision:
        lines += f"  decision: {decision}\n"
    if reachability:
        lines += f"  reachability: {reachability}\n"
    if projection:
        lines += f"  projection: {projection}\n"
    lines += f"  {note}\n\n"
    return lines


def append_entry(
    path: Path,
    title: str,
    commit_a: str,
    commit_b: str,
    stage: str,
    comparison: Comparison,
    note: str,
    *,
    t_label: str = "Welch",
    regime: str | None = None,
    reachability: str | None = None,
    projection: str | None = None,
    decision: str | None = None,
) -> None:
    """Append one entry to a logbook file."""
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"# {path.stem}\n\nAppend-only logbook; entries are written"
            " by `velo`. Never edit or delete entries.\n\n",
            encoding="utf-8",
        )
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            _entry(
                title,
                commit_a,
                commit_b,
                stage,
                comparison,
                note,
                t_label=t_label,
                regime=regime,
                reachability=reachability,
                projection=projection,
                decision=decision,
            )
        )


def record_verdict(
    store: Store,
    config: Config,
    *,
    run_a: int,
    run_b: int,
    stage: str,
    title: str,
    note: str,
    phase: str | None = None,
    reachability: str = "",
    projection_id: int | None = None,
) -> Path:
    """Write one verdict to the right logbook and record the decision.

    Args:
        store: Benchmark store.
        config: Project manifest.
        run_a: Baseline run id.
        run_b: Variant run id.
        stage: Stage the caller wants to record on.
        title: Short entry title.
        note: Free-form explanation.
        phase: Candidate phase (used for the stage-of-record policy).
        reachability: Production call site the stage exercises.
        projection_id: Optional projection backing an unresolved result.

    Returns:
        The logbook path written.

    Raises:
        ValueError: When the comparison is missing, the policy is
            violated, or the verdict is not recordable.
    """
    resolved = policy.stage_of_record(config.policy, phase, stage)
    row = store.fetch_comparison(run_a, run_b, resolved)
    if row is None:
        raise ValueError(
            f"no comparison for ({run_a}, {run_b}, {resolved});"
            " run 'velo compare' first"
        )
    already = store.fetch_decision(int(row["id"]))
    if already is not None:
        raise ValueError(
            f"comparison {row['id']} already decided ({already['decision']})"
            f" in {already['logbook_file']}; the logbook is append-only,"
            " so amend the existing entry instead of recording a second one"
        )
    comparison = comparison_from_row(row)
    decision = policy.decide(
        config.policy,
        comparison.verdict,
        phase,
        row.get("regime"),
    )
    if comparison.verdict is Verdict.INSUFFICIENT_DATA:
        raise ValueError("insufficient_data is not recordable")
    grain = str(store.fetch_run(run_a).get("granularity"))
    t_label = "paired log-speedup" if grain == "pipeline" else "Welch"
    run_a_row = store.fetch_run(run_a)
    run_b_row = store.fetch_run(run_b)
    target = config.workspace.root / policy.logbook_for(config.policy, decision)
    append_entry(
        target,
        title,
        str(run_a_row["source_commit"]),
        str(run_b_row["source_commit"]),
        resolved,
        comparison,
        note,
        t_label=t_label,
        regime=row.get("regime"),
        reachability=reachability or None,
        decision=str(decision),
    )
    store.insert_decision(
        comparison_id=int(row["id"]),
        decision=str(decision),
        reachability_note=reachability,
        logbook_file=target.name,
        projection_id=projection_id,
    )
    logger.info("decision %s -> %s", decision, target)
    return target
