"""Rendering and exporting stored results."""

from __future__ import annotations

import json
from typing import Any

from velo.store import Store


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}g}"
    return str(value)


def comparison_table(rows: list[dict[str, Any]]) -> str:
    """Render comparisons as a Markdown table."""
    header = (
        "| stage | n | mean A | mean B | speedup | p | d | MDE |"
        " verdict |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
    )
    body = "".join(
        f"| {row['stage']} | {row['n_a']}/{row['n_b']}"
        f" | {_fmt(row.get('mean_a'))} | {_fmt(row.get('mean_b'))}"
        f" | {_fmt(row.get('speedup'))} | {_fmt(row.get('p_value'))}"
        f" | {_fmt(row.get('cohens_d'))} | {_fmt(row.get('mde_rel'))}"
        f" | {row.get('verdict')} |\n"
        for row in rows
    )
    return header + body


def report_markdown(store: Store, run_a: int, run_b: int) -> str:
    """Markdown report for one run pair."""
    first = store.fetch_run(run_a)
    second = store.fetch_run(run_b)
    rows = store.fetch_comparisons(run_a, run_b)
    lines = [
        f"# Comparison {run_a} vs {run_b}",
        "",
        f"- baseline: `{first['source_commit']}` ({first['variant']})",
        f"- variant:  `{second['source_commit']}` ({second['variant']})",
        f"- project: {first['project']}",
        "",
        comparison_table(rows) if rows else "No comparisons stored.\n",
    ]
    return "\n".join(lines) + "\n"


def export_json(store: Store, run_ids: list[int]) -> str:
    """Export runs, samples, and comparisons as JSON."""
    payload: dict[str, Any] = {"runs": [], "samples": [], "comparisons": []}
    for run_id in run_ids:
        payload["runs"].append(store.fetch_run(run_id))
        rows = store.conn.execute(
            "SELECT * FROM benchmark_samples WHERE run_id = ? ORDER BY id",
            (run_id,),
        ).fetchall()
        payload["samples"].extend(dict(row) for row in rows)
    if len(run_ids) >= 2:
        for index in range(1, len(run_ids)):
            payload["comparisons"].extend(
                store.fetch_comparisons(run_ids[0], run_ids[index])
            )
    return json.dumps(payload, indent=2, sort_keys=True, default=str)
