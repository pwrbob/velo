"""Comparing runs and persisting verdicts.

``compare_runs`` is the only writer of comparison rows. Micro stages
(no input ids) use the pooled Welch test; stages with input ids use the
paired-across-inputs test.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from velo.config import Config
from velo.model import BenchRow, Comparison
from velo.stats import compare, compare_paired
from velo.store import Store

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StageMeta:
    """Analysis metadata for one stage.

    Attributes:
        regime: Regime tag of the row.
        phase: Pipeline phase of the row.
        direction: ``lower`` or ``higher`` is better.
        mde: Optional per-row MDE target.
    """

    regime: str | None = None
    phase: str | None = None
    direction: str = "lower"
    mde: float | None = None


def _oriented(values: list[float], direction: str) -> list[float]:
    """Map values onto a lower-is-faster scale for comparison."""
    if direction == "lower":
        return values
    oriented: list[float] = []
    for value in values:
        if value <= 0:
            oriented.append(float("inf"))
        else:
            oriented.append(1.0 / value)
    return oriented


def compare_runs(
    store: Store,
    run_a: int,
    run_b: int,
    *,
    stage_meta: Mapping[str, StageMeta] | None = None,
    alpha: float = 0.05,
    mde_micro: float = 0.01,
    mde_pipeline: float = 0.05,
    persist: bool = True,
) -> dict[str, Comparison]:
    """Compare two runs stage by stage and persist the verdicts.

    Args:
        store: Benchmark store.
        run_a: Baseline run id.
        run_b: Variant run id.
        stage_meta: Optional metadata by stage name.
        alpha: Significance threshold.
        mde_micro: Default MDE target for micro stages.
        mde_pipeline: Default MDE target for stages with inputs.
        persist: Write the comparisons to the store. Set False for a
            dry run: compute the verdicts without touching the database,
            which is what verification of imported history uses.

    Returns:
        The comparisons by stage: stages present in both runs with at
        least one successful sample on each side. A stage without data is
        skipped with a warning instead of producing a comparison from
        nothing.
    """
    meta = dict(stage_meta or {})
    if not meta:
        stored = store.fetch_run_params(run_a).get("rows", {})
        if isinstance(stored, dict):
            for name, tags in stored.items():
                if isinstance(tags, dict):
                    meta[str(name)] = StageMeta(
                        regime=tags.get("regime"),
                        phase=tags.get("phase"),
                        direction=str(tags.get("direction", "lower")),
                        mde=tags.get("mde"),
                    )
    stages = sorted(
        set(store.fetch_stages(run_a)) & set(store.fetch_stages(run_b))
    )
    results: dict[str, Comparison] = {}
    for stage in stages:
        info = meta.get(stage, StageMeta())
        grouped_a = store.fetch_samples_grouped(run_a, stage)
        grouped_b = store.fetch_samples_grouped(run_b, stage)
        has_inputs = any(key is not None for key in grouped_a) or any(
            key is not None for key in grouped_b
        )
        if not any(grouped_a.values()) or not any(grouped_b.values()):
            logger.warning(
                "stage %s: no successful samples on %s; not comparable,"
                " skipped",
                stage,
                (
                    "both sides"
                    if not any(grouped_a.values())
                    and not any(grouped_b.values())
                    else (
                        "baseline" if not any(grouped_a.values()) else "variant"
                    )
                ),
            )
            continue
        target = info.mde
        if has_inputs:
            a_by_input = {
                str(k): _oriented(v, info.direction)
                for k, v in grouped_a.items()
                if k is not None
            }
            b_by_input = {
                str(k): _oriented(v, info.direction)
                for k, v in grouped_b.items()
                if k is not None
            }
            comparison = compare_paired(
                a_by_input,
                b_by_input,
                alpha,
                target or mde_pipeline,
            )
            regime = info.regime
            phase = info.phase or "pipeline"
        else:
            comparison = compare(
                _oriented(grouped_a.get(None, []), info.direction),
                _oriented(grouped_b.get(None, []), info.direction),
                alpha,
                target or mde_micro,
            )
            regime = info.regime
            phase = info.phase
        if persist:
            store.insert_comparison(
                run_a,
                run_b,
                stage,
                comparison,
                regime=regime,
                phase=phase,
            )
        logger.info(
            "stage %s: speedup %.4f, p=%s, verdict %s",
            stage,
            comparison.speedup,
            (
                f"{comparison.p_value:.3g}"
                if comparison.p_value is not None
                else "n/a"
            ),
            comparison.verdict,
        )
        results[stage] = comparison
    return results


def stage_meta_from_rows(
    rows: Iterable[BenchRow], config: Config
) -> dict[str, StageMeta]:
    """Build stage metadata from parsed rows and a configuration.

    Args:
        rows: Iterable of BenchRow.
        config: A Config instance (duck-typed to avoid a cycle).

    Returns:
        Metadata keyed by row name.
    """
    result: dict[str, StageMeta] = {}
    for row in rows:
        definition = config.metric(row.metric)
        result[row.name] = StageMeta(
            regime=row.regime,
            phase=row.phase,
            direction=definition.direction,
            mde=row.mde,
        )
    return result
