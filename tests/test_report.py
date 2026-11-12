"""Rendering and exporting stored results."""

from __future__ import annotations

from unittest.mock import Mock

from velo.report import comparison_table, export_json, report_markdown


def _row() -> dict[str, object]:
    return {
        "stage": "compute",
        "n_a": 2,
        "n_b": 3,
        "mean_a": 1.0,
        "mean_b": 2.0,
        "speedup": 0.5,
        "p_value": 0.01,
        "cohens_d": 0.1,
        "mde_rel": 0.1,
        "verdict": "b_slower",
    }


def test_comparison_table_renders_header_and_values() -> None:
    table = comparison_table([_row()])
    assert "| stage | n |" in table
    assert "| compute | 2/3 |" in table
    assert "b_slower" in table


def test_comparison_table_renders_missing_values() -> None:
    row = _row()
    row["p_value"] = None
    row["mde_rel"] = None
    table = comparison_table([row])
    assert "n/a" in table


def test_report_markdown_uses_run_metadata() -> None:
    store = Mock()
    store.fetch_run.return_value = {
        "source_commit": "abc123",
        "variant": "a",
        "project": "demo",
    }
    store.fetch_comparisons.return_value = []
    text = report_markdown(store, 1, 2)
    assert "abc123" in text
    assert "demo" in text
    assert "No comparisons stored." in text


def test_report_markdown_includes_table() -> None:
    store = Mock()
    store.fetch_run.return_value = {
        "source_commit": "abc",
        "variant": "a",
        "project": "demo",
    }
    store.fetch_comparisons.return_value = [_row()]
    text = report_markdown(store, 1, 2)
    assert "| compute | 2/3 |" in text


def test_export_json_includes_runs_and_comparisons() -> None:
    store = Mock()
    store.fetch_run.return_value = {"id": 1}
    store.conn.execute.return_value.fetchall.return_value = []
    store.fetch_comparisons.return_value = [_row()]
    text = export_json(store, [1, 2])
    assert '"id": 1' in text
    assert '"compute"' in text
