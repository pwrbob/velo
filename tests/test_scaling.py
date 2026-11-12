import pytest

from velo.scaling import (
    amdahl_project,
    fit_phase,
    fit_phases,
    leave_one_out,
    phase_shares_at,
)


def test_fit_recovers_power_law() -> None:
    fit = fit_phase([10, 100, 1000], [2.0, 20.0, 200.0])
    assert fit.predict(100) == pytest.approx(20.0, rel=1e-6)


def test_shares_sum_to_one() -> None:
    fits = fit_phases(
        {
            "a": [(10, 1.0), (100, 10.0), (1000, 100.0)],
            "b": [(10, 1.0), (100, 10.0), (1000, 100.0)],
        }
    )
    shares = phase_shares_at(fits, 100)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert shares["a"] == pytest.approx(0.5)


def test_amdahl_projection() -> None:
    shares = {"compute": 0.5, "io": 0.5}
    assert amdahl_project(2.0, "compute", shares) == pytest.approx(
        1.3333, rel=1e-3
    )
    assert amdahl_project(1.0, "compute", shares) == pytest.approx(1.0)


def test_amdahl_unknown_phase() -> None:
    with pytest.raises(ValueError):
        amdahl_project(2.0, "nope", {"compute": 1.0})


def test_leave_one_out_is_small_for_clean_data() -> None:
    rows = {"a": [(10, 1.0), (100, 10.0), (1000, 100.0), (10000, 1000.0)]}
    errors = leave_one_out(rows)
    assert errors["a"] < 0.05


def _store_with_ladder(tmp_path):
    from velo.store import Store

    store = Store(tmp_path / "bench.db")
    hardware = store.hardware_id("host", "cpu", 1)
    run = store.insert_run(
        project="demo",
        source_commit="0" * 40,
        variant="baseline",
        granularity="pipeline",
        config_hash="x",
        hardware_id=hardware,
        environment="{}",
    )
    for input_id, sizes in (("c10", (1.0, 2.0)), ("c100", (10.0, 4.0))):
        for stage, value in (("a", sizes[0]), ("b", sizes[1])):
            store.insert_sample(
                run_id=run,
                stage=stage,
                binary="pipeline",
                value=value,
                input_id=input_id,
                metric="wall",
                unit="s",
            )
    return store, run


def test_ladder_is_read_from_the_store(tmp_path) -> None:
    from velo import scaling

    store, run = _store_with_ladder(tmp_path)
    ladder = scaling.load_ladder(
        store,
        [run],
        sizes={"c10": 10.0, "c100": 100.0},
        model=scaling.transform("identity"),
    )
    assert sorted(ladder) == ["a", "b"]
    assert [coordinate for coordinate, _ in ladder["a"]] == [10.0, 100.0]
    assert [value for _, value in ladder["a"]] == [1.0, 10.0]
    store.close()


def test_ladder_needs_a_size_for_every_input(tmp_path) -> None:
    from velo import scaling

    store, run = _store_with_ladder(tmp_path)
    with pytest.raises(scaling.ScalingError, match="c100"):
        scaling.load_ladder(
            store,
            [run],
            sizes={"c10": 10.0},
            model=scaling.transform("identity"),
        )
    store.close()


def test_stage_sums_roll_up_a_report_phase(tmp_path) -> None:
    from velo import scaling

    store, run = _store_with_ladder(tmp_path)
    ladder = scaling.load_ladder(
        store,
        [run],
        sizes={"c10": 10.0, "c100": 100.0},
        model=scaling.transform("identity"),
        sums={"total": ("a", "b")},
    )
    assert [value for _, value in ladder["total"]] == [3.0, 14.0]
    store.close()


def test_fit_ladder_shares_and_leave_one_out(tmp_path) -> None:
    from velo import scaling
    from velo.store import Store

    store = Store(tmp_path / "bench.db")
    hardware = store.hardware_id("host", "cpu", 1)
    run = store.insert_run(
        project="demo",
        source_commit="0" * 40,
        variant="baseline",
        granularity="pipeline",
        config_hash="x",
        hardware_id=hardware,
        environment="{}",
    )
    for size, (a, b) in (
        (10.0, (1.0, 9.0)),
        (20.0, (2.0, 18.0)),
        (40.0, (4.0, 36.0)),
        (80.0, (8.0, 72.0)),
    ):
        for stage, value in (("a", a), ("b", b)):
            store.insert_sample(
                run_id=run,
                stage=stage,
                binary="pipeline",
                value=value,
                input_id=f"c{int(size)}",
                metric="wall",
                unit="s",
            )
    ladder = scaling.load_ladder(
        store,
        [run],
        sizes={f"c{int(s)}": s for s in (10.0, 20.0, 40.0, 80.0)},
        model=scaling.transform("identity"),
    )
    report = scaling.fit_ladder(
        ladder, scaling.transform("identity"), target_size=160.0
    )
    assert report.shares["a"] == pytest.approx(0.1)
    assert report.shares["b"] == pytest.approx(0.9)
    assert report.errors["a"] == pytest.approx(0.0, abs=1e-6)
    assert "| a |" in scaling.describe(report)
    store.close()


def test_a_project_model_is_a_callable(tmp_path, monkeypatch) -> None:
    from velo import scaling

    module = tmp_path / "model_mod.py"
    module.write_text("def m(size):\n    return size ** 2\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    function = scaling.transform("model_mod:m")
    assert function(3.0) == 9.0


def test_an_unloadable_model_is_an_error(tmp_path) -> None:
    from velo import scaling

    with pytest.raises(scaling.ScalingError):
        scaling.transform("not_a_module:thing")
    with pytest.raises(scaling.ScalingError):
        scaling.transform("nonsense")


def test_curvature_needs_four_points() -> None:
    """Three points and three coefficients interpolate; do not fit it."""
    from velo.scaling import fit_phase

    fit = fit_phase([10.0, 100.0, 1000.0], [2.0, 20.0, 200.0])
    assert fit.curvature is False
    fit4 = fit_phase(
        [10.0, 100.0, 1000.0, 10000.0], [2.0, 20.0, 200.0, 2000.0]
    )
    assert fit4.curvature is True
