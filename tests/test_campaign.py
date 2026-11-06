from pathlib import Path

from velo import campaign
from velo.config import Config
from velo.model import Variant
from velo.store import Store
from velo.suite import load_suite


def test_campaign_interleaves_and_compares(project: Path) -> None:
    config = Config.load(project)
    rows = load_suite(
        project / "suite.rc",
        metrics=config.metrics,
        regimes=config.policy.regimes,
    )
    store = Store(config.workspace.db_path)
    result = campaign.run_campaign(
        store,
        config,
        variants=[
            Variant(ref="HEAD", label="baseline"),
            Variant(ref="HEAD", label="variant"),
        ],
        rows=rows,
        rounds=2,
        reps=2,
        threads=1,
        note="sanity",
    )
    assert len(result.runs) == 2
    for run_id in result.runs:
        assert store.fetch_samples(run_id, "small") == store.fetch_samples(
            run_id, "small"
        )
        assert len(store.fetch_samples(run_id, "small")) == 4
    comparisons = result.comparisons["variant"]
    assert set(comparisons) == {"small", "large"}
    for comparison in comparisons.values():
        assert comparison.n_a == 4
        assert comparison.n_b == 4
    from velo import analyze

    analyze.compare_runs(store, result.runs[0], result.runs[1])
    stored = store.fetch_comparison(result.runs[0], result.runs[1], "large")
    assert stored is not None
    assert stored["regime"] == "large"
    assert stored["phase"] == "compute"
    store.close()


def test_duplicate_labels_are_rejected(project: Path) -> None:
    config = Config.load(project)
    rows = load_suite(
        project / "suite.rc",
        metrics=config.metrics,
        regimes=config.policy.regimes,
    )
    store = Store(config.workspace.db_path)
    try:
        campaign.run_campaign(
            store,
            config,
            variants=[
                Variant(ref="HEAD", label="same"),
                Variant(ref="HEAD", label="same"),
            ],
            rows=rows,
            rounds=1,
            reps=1,
            threads=1,
        )
    except ValueError as exc:
        assert "unique" in str(exc)
    else:
        raise AssertionError("expected ValueError")
    finally:
        store.close()


def test_campaign_refuses_when_locked(project: Path) -> None:
    import pytest

    from velo.workspace import WorkspaceLocked

    config = Config.load(project)
    rows = load_suite(
        project / "suite.rc",
        metrics=config.metrics,
        regimes=config.policy.regimes,
    )
    store = Store(config.workspace.db_path)
    with config.workspace.lock("campaign"), pytest.raises(WorkspaceLocked):
        campaign.run_campaign(
            store,
            config,
            variants=[
                Variant(ref="HEAD", label="a"),
                Variant(ref="HEAD", label="b"),
            ],
            rows=rows,
            rounds=1,
            reps=1,
            threads=1,
        )
    store.close()
