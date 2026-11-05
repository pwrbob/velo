from velo.config import PolicyConfig
from velo.model import Verdict
from velo.policy import (
    Decision,
    decide,
    large_regime_ok,
    logbook_for,
    stage_of_record,
)


def test_stage_of_record_mapping() -> None:
    policy = PolicyConfig(stage_of_record={"compute": "large"})
    assert stage_of_record(policy, "compute", "large") == "large"
    assert stage_of_record(policy, "other", "row") == "row"
    assert stage_of_record(policy, None, "row") == "row"


def test_stage_of_record_mismatch_raises() -> None:
    policy = PolicyConfig(stage_of_record={"compute": "large"})
    try:
        stage_of_record(policy, "compute", "small")
    except ValueError as exc:
        assert "requires stage of record" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_large_regime_gate() -> None:
    policy = PolicyConfig(require_large_regime=True)
    assert large_regime_ok(policy, "compute", "large")
    assert not large_regime_ok(policy, "compute", "small")
    assert not large_regime_ok(policy, "compute", None)
    relaxed = PolicyConfig(require_large_regime=False)
    assert large_regime_ok(relaxed, "compute", "small")


def test_decide() -> None:
    policy = PolicyConfig(require_large_regime=True)
    assert decide(policy, Verdict.B_FASTER, "x", "large") is Decision.ACCEPT
    assert decide(policy, Verdict.B_FASTER, "x", "small") is Decision.UNRESOLVED
    assert decide(policy, Verdict.B_SLOWER, "x", "large") is Decision.REJECT
    assert decide(policy, Verdict.NO_DIFF, "x", "large") is Decision.REJECT
    assert (
        decide(policy, Verdict.UNDERPOWERED, "x", "large")
        is Decision.UNRESOLVED
    )


def test_insufficient_data_is_not_recordable() -> None:
    try:
        decide(PolicyConfig(), Verdict.INSUFFICIENT_DATA, "x", "large")
    except ValueError as exc:
        assert "insufficient_data" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_logbook_targets() -> None:
    policy = PolicyConfig()
    assert logbook_for(policy, Decision.ACCEPT) == "IMPROVEMENTS.md"
    assert logbook_for(policy, Decision.REJECT) == "NEGATIVE.md"
    assert logbook_for(policy, Decision.UNRESOLVED) == "UNRESOLVED.md"
