from pathlib import Path

from velo import analyze, logbook
from velo.config import Config
from velo.model import BenchRow
from velo.store import Store


def test_record_verdict_appends_and_persists(project: Path) -> None:
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    hardware = store.hardware_id("host", "cpu", 4)
    run_a = store.insert_run(
        project="demo",
        source_commit="a" * 40,
        variant="a",
        granularity="micro",
        hardware_id=hardware,
    )
    run_b = store.insert_run(
        project="demo",
        source_commit="b" * 40,
        variant="b",
        granularity="micro",
        hardware_id=hardware,
    )
    for value in (10.0, 10.1, 9.9, 10.05):
        store.insert_sample(
            run_id=run_a, stage="large", binary="b", value=value
        )
    for value in (8.0, 8.1, 7.9, 8.05):
        store.insert_sample(
            run_id=run_b, stage="large", binary="b", value=value
        )
    rows = [BenchRow(name="large", binary="b", phase="compute", regime="large")]
    analyze.compare_runs(
        store,
        run_a,
        run_b,
        stage_meta=analyze.stage_meta_from_rows(rows, config),
    )
    path = logbook.record_verdict(
        store,
        config,
        run_a=run_a,
        run_b=run_b,
        stage="large",
        title="faster loop",
        note="tightened the inner loop",
        phase="compute",
        reachability="hot path",
    )
    text = path.read_text(encoding="utf-8")
    assert "faster loop" in text
    assert "b_faster" in text
    assert "hot path" in text
    count = store.conn.execute(
        "SELECT count(*) AS c FROM benchmark_decisions"
    ).fetchone()["c"]
    assert count == 1
    store.close()
