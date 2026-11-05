"""Interleaved scheduling.

Alternating small rounds of the variants makes comparisons robust
against slow system-load drift on a shared machine.
"""

from __future__ import annotations


def interleave_schedule(
    rounds: int,
    reps: int,
    variants: tuple[str, ...] = ("A", "B"),
) -> list[tuple[str, int, int]]:
    """Return the (variant, round, rep) execution order.

    Args:
        rounds: Number of rounds.
        reps: Repetitions per variant per round.
        variants: Variant names in a stable order.

    Returns:
        One tuple per execution: all reps of the first variant in a
        round, then the next variant, and so on.

    Raises:
        ValueError: If rounds or reps is not positive, or no variants
            were given.
    """
    if rounds < 1 or reps < 1:
        raise ValueError("rounds and reps must be positive")
    if not variants:
        raise ValueError("at least one variant is required")
    return [
        (variant, r, i)
        for r in range(rounds)
        for variant in variants
        for i in range(reps)
    ]
