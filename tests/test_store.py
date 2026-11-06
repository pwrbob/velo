from pathlib import Path

from velo.model import Comparison, Verdict
from velo.store import Store


def make_store(tmp_path: Path) -> Store:
    return Store(tmp_path / "bench.db")


def seed(store: Store) -> tuple[int, int]:
    hardware = store.hardware_id("host", "cpu", 8)
    run_a = store.insert_run(
        project="demo",
        source_commit="a" * 40,
        variant="baseline",
        hardware_id=hardware,
    )
    run_b = store.insert_run(
        project="demo",
        source_commit="b" * 40,
        variant="variant",
        hardware_id=hardware,
    )
    for value in (10.0, 10.2, 9.8, 10.1):
        store.insert_sample(
            run_id=run_a,
            stage="x",
            binary="bin",
            value=value,
            wall_seconds=value,
        )
    for value in (8.0, 8.1, 7.9, 8.2):
        store.insert_sample(
            run_id=run_b,
            stage="x",
            binary="bin",
            value=value,
            wall_seconds=value,
        )
    return run_a, run_b


def test_roundtrip_and_grouping(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    run_a, run_b = seed(store)
    assert store.fetch_stages(run_a) == ["x"]
    assert store.fetch_samples(run_a, "x") == [10.0, 10.2, 9.8, 10.1]
    grouped = store.fetch_samples_grouped(run_a, "x")
    assert grouped[None] == [10.0, 10.2, 9.8, 10.1]
    assert store.fetch_run(run_b)["variant"] == "variant"
    store.close()


def test_comparison_upsert(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    run_a, run_b = seed(store)
    comparison = Comparison(
        n_a=4,
        n_b=4,
        mean_a=10.0,
        mean_b=8.0,
        stddev_a=0.1,
        stddev_b=0.1,
        speedup=1.25,
        p_value=0.001,
        cohens_d=5.0,
        alpha=0.05,
        verdict=Verdict.B_FASTER,
        mde_rel=0.01,
        powered=True,
    )
    first = store.insert_comparison(
        run_a, run_b, "x", comparison, regime="large"
    )
    second = store.insert_comparison(
        run_a, run_b, "x", comparison, regime="large"
    )
    assert first == second
    row = store.fetch_comparison(run_a, run_b, "x")
    assert row is not None
    assert row["verdict"] == "b_faster"
    assert row["regime"] == "large"
    store.close()


def test_decision_and_projection(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    run_a, run_b = seed(store)
    comparison = Comparison(
        4, 4, 10.0, 8.0, 0.1, 0.1, 1.25, 0.001, 5.0, 0.05, Verdict.B_FASTER
    )
    comparison_id = store.insert_comparison(run_a, run_b, "x", comparison)
    projection = store.insert_projection(
        method="test", comparison_id=comparison_id, target_size=100
    )
    decision = store.insert_decision(
        comparison_id=comparison_id,
        decision="accept",
        reachability_note="hot loop",
        logbook_file="IMPROVEMENTS.md",
        projection_id=projection,
    )
    assert decision > 0
    assert store.fetch_projection(projection)["method"] == "test"
    store.truncate_all()
    assert store.fetch_runs() == []
    store.close()


def test_fail_orphan_runs(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    hardware = store.hardware_id("host", "cpu", 4)
    run = store.insert_run(
        project="demo",
        source_commit="c" * 40,
        variant="v",
        hardware_id=hardware,
    )
    assert store.fail_orphan_runs() == 1
    assert store.fetch_run(run)["status"] == "failed"
    assert store.fail_orphan_runs() == 0
    store.close()
