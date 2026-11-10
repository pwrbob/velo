"""Config-driven retention policy: verdicts to decisions.

A project states which stage of record each phase requires and whether a
win must be measured at the ``large`` regime. ``accept`` requires both a
significant speedup and, when required, a large-regime comparison.
"""

from __future__ import annotations

from enum import StrEnum

from velo.config import PolicyConfig
from velo.model import Verdict


class Decision(StrEnum):
    """Candidate-level decision."""

    ACCEPT = "accept"
    REJECT = "reject"
    UNRESOLVED = "unresolved"


def stage_of_record(policy: PolicyConfig, phase: str | None, stage: str) -> str:
    """Resolve the stage of record for a candidate.

    A phase may name several acceptable stages (a sieving result is
    recordable on a whole-host row or on a CPU-only row, for example);
    the caller's stage is kept when it is one of them.

    Args:
        policy: Project policy.
        phase: Candidate phase; None means the caller's stage is used.
        stage: The stage the caller wants to record on.

    Returns:
        The stage of record.

    Raises:
        ValueError: When the phase requires a different stage.
    """
    if not phase:
        return stage
    allowed = policy.stage_of_record.get(phase)
    if not allowed:
        return stage
    if stage not in allowed:
        wanted = " or ".join(repr(name) for name in allowed)
        raise ValueError(
            f"phase {phase!r} requires stage of record {wanted},"
            f" not {stage!r}"
        )
    return stage


def large_regime_ok(
    policy: PolicyConfig, phase: str | None, regime: str | None
) -> bool:
    """Whether a comparison's regime satisfies the retention bar."""
    if not policy.require_large_regime:
        return True
    return (regime or "small") == "large"


def decide(
    policy: PolicyConfig,
    verdict: Verdict,
    phase: str | None,
    regime: str | None,
) -> Decision:
    """Map a verdict to a decision under the project's policy.

    Args:
        policy: Project policy.
        verdict: Statistical verdict.
        phase: Candidate phase.
        regime: Regime tag of the comparison.

    Returns:
        The decision.

    Raises:
        ValueError: On ``insufficient_data``, which is not recordable.
    """
    if verdict is Verdict.INSUFFICIENT_DATA:
        raise ValueError("insufficient_data is not recordable")
    if verdict is Verdict.B_FASTER:
        return (
            Decision.ACCEPT
            if large_regime_ok(policy, phase, regime)
            else Decision.UNRESOLVED
        )
    if verdict is Verdict.B_SLOWER:
        return Decision.REJECT
    if verdict is Verdict.NO_DIFF:
        return Decision.REJECT
    return Decision.UNRESOLVED


def logbook_for(policy: PolicyConfig, decision: Decision) -> str:
    """File name for a decision."""
    try:
        return policy.logbook[str(decision)]
    except KeyError as exc:
        raise ValueError(
            f"no logbook configured for decision {decision!s}"
        ) from exc
