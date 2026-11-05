"""Scaling fits and Amdahl projections.

The caller provides measured ``(x, seconds)`` points per phase; the fit
is a least-squares polynomial in ``ln x``. A phase speedup measured at
one size is then projected to a target size through the fitted shares.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import log

import numpy as np


@dataclass(frozen=True)
class PhaseFit:
    """A fitted phase cost curve: ``ln T = a + b ln x + d (ln x)^2``."""

    a: float
    b: float
    d: float
    n: int
    curvature: bool = True

    def predict(self, x: float) -> float:
        """Predicted seconds at size ``x``."""
        if x <= 0:
            raise ValueError("x must be positive")
        lx = log(x)
        value = self.a + self.b * lx
        if self.curvature:
            value += self.d * lx * lx
        return float(np.exp(value))


def fit_phase(
    xs: Sequence[float],
    seconds: Sequence[float],
    *,
    curvature: bool = True,
) -> PhaseFit:
    """Fit one phase from measured points.

    Args:
        xs: Size values (positive).
        seconds: Measured seconds (positive).
        curvature: Include the squared-log term.

    Returns:
        The fitted curve.

    Raises:
        ValueError: On fewer than two points or non-positive values.
    """
    if len(xs) != len(seconds) or len(xs) < 2:
        raise ValueError("need at least two (x, seconds) pairs")
    if any(x <= 0 for x in xs) or any(s <= 0 for s in seconds):
        raise ValueError("x and seconds must be positive")
    lx = np.log(np.asarray(xs, dtype=float))
    ly = np.log(np.asarray(seconds, dtype=float))
    columns = [np.ones_like(lx), lx]
    if curvature and len(xs) >= 3:
        columns.append(lx * lx)
    else:
        curvature = False
    design = np.column_stack(columns)
    coef, *_ = np.linalg.lstsq(design, ly, rcond=None)
    return PhaseFit(
        a=float(coef[0]),
        b=float(coef[1]),
        d=float(coef[2]) if curvature else 0.0,
        n=len(xs),
        curvature=curvature,
    )


def fit_phases(
    rows: Mapping[str, Sequence[tuple[float, float]]],
    *,
    curvature: bool = True,
) -> dict[str, PhaseFit]:
    """Fit every phase of a mapping of ``phase -> [(x, seconds)]``."""
    fits: dict[str, PhaseFit] = {}
    for phase, points in rows.items():
        xs = [point[0] for point in points]
        seconds = [point[1] for point in points]
        fits[phase] = fit_phase(xs, seconds, curvature=curvature)
    return fits


def phase_shares_at(fits: Mapping[str, PhaseFit], x: float) -> dict[str, float]:
    """Fraction of total predicted time contributed by each phase."""
    predicted = {phase: fit.predict(x) for phase, fit in fits.items()}
    total = sum(predicted.values())
    if total <= 0:
        raise ValueError("predicted total time is not positive")
    return {phase: value / total for phase, value in predicted.items()}


def amdahl_project(
    phase_speedup: float,
    phase: str,
    shares: Mapping[str, float],
) -> float:
    """Total speedup from one phase's speedup and the phase shares.

    Args:
        phase_speedup: Speedup of ``phase`` (greater than one is faster).
        phase: Phase name.
        shares: Phase time shares at the target size.

    Returns:
        Total speedup.

    Raises:
        ValueError: When the phase is unknown or the speedup is not
            positive.
    """
    if phase not in shares:
        raise ValueError(f"phase {phase!r} not in shares {sorted(shares)}")
    if phase_speedup <= 0:
        raise ValueError("phase_speedup must be positive")
    share = shares[phase]
    return 1.0 / ((1.0 - share) + share / phase_speedup)


def leave_one_out(
    rows: Mapping[str, Sequence[tuple[float, float]]],
    *,
    curvature: bool = True,
) -> dict[str, float]:
    """Root-mean-square relative error of leave-one-out predictions.

    Args:
        rows: Phase -> measured (x, seconds) points.
        curvature: Fit with the squared-log term.

    Returns:
        Phase -> RMS relative error (0.02 means 2%). Empty when every
        phase has fewer than three points.
    """
    errors: dict[str, float] = {}
    for phase, sequence in rows.items():
        points = list(sequence)
        if len(points) < 3:
            continue
        rel: list[float] = []
        for index in range(len(points)):
            train = points[:index] + points[index + 1 :]
            test_x, test_s = points[index]
            fitted = fit_phase(
                [p[0] for p in train],
                [p[1] for p in train],
                curvature=curvature,
            )
            predicted = fitted.predict(test_x)
            rel.append(abs(predicted - test_s) / test_s)
        errors[phase] = float(np.sqrt(np.mean(np.square(rel))))
    return errors
