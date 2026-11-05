from pathlib import Path

from velo import analyze
from velo.config import Config
from velo.model import BenchRow
from velo.store import Store


def _seed(store: Store, project: Path) -> tuple[int, int]:
    hardware = store.hardware_id("host", "cpu", 4)
    run_a = store.insert_run(
        project="demo",
        source_commit="a" * 40,
        variant="a",
        hardware_id=hardware,
    )
    run_b = store.insert_run(
        project="demo",
        source_commit="b" * 40,
        variant="b",
        hardware_id=hardware,
    )
    return run_a, run_b


def test_compare_runs_micro(project: Path) -> None:
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    run_a, run_b = _seed(store, project)
    for value in (10.0, 10.1, 9.9, 10.05):
        store.insert_sample(run_id=run_a, stage="x", binary="b", value=value)
    for value in (8.0, 8.1, 7.9, 8.05):
        store.insert_sample(run_id=run_b, stage="x", binary="b", value=value)
    rows = [BenchRow(name="x", binary="b", phase="compute", regime="large")]
    meta = analyze.stage_meta_from_rows(rows, config)
    results = analyze.compare_runs(store, run_a, run_b, stage_meta=meta)
    assert results["x"].verdict.value == "b_faster"
    stored = store.fetch_comparison(run_a, run_b, "x")
    assert stored is not None
    assert stored["phase"] == "compute"
    assert stored["regime"] == "large"
    store.close()


def test_direction_higher_means_more_is_better(project: Path) -> None:
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    run_a, run_b = _seed(store, project)
    for value in (100.0, 101.0, 99.0, 100.5):
        store.insert_sample(run_id=run_a, stage="t", binary="b", value=value)
    for value in (200.0, 201.0, 199.0, 200.5):
        store.insert_sample(run_id=run_b, stage="t", binary="b", value=value)
    meta = {"t": analyze.StageMeta(phase="compute", direction="higher")}
    result = analyze.compare_runs(store, run_a, run_b, stage_meta=meta)["t"]
    assert result.verdict.value == "b_faster"
    store.close()


def test_pipeline_comparison_is_paired(project: Path) -> None:
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    run_a, run_b = _seed(store, project)
    for input_id, base in (("x", 5.0), ("y", 10.0), ("z", 20.0)):
        for delta in (0.0, 0.1):
            store.insert_sample(
                run_id=run_a,
                stage="total",
                binary="p",
                value=base + delta,
                input_id=input_id,
            )
            store.insert_sample(
                run_id=run_b,
                stage="total",
                binary="p",
                value=base * 0.5 + delta,
                input_id=input_id,
            )
    result = analyze.compare_runs(store, run_a, run_b)["total"]
    assert result.n_a == 3
    assert result.verdict.value == "b_faster"
    store.close()
