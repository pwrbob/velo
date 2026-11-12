"""Scaling fits and Amdahl projections.

The caller provides measured ``(x, seconds)`` points per phase; the fit
is a least-squares polynomial in ``ln x``. A phase speedup measured at
one size is then projected to a target size through the fitted shares.

``x`` is the model coordinate, so the caller decides the model: the size
itself (a power law), or a project transform of it (for a cost that
grows like ``L(N) = (ln N)^(1/3) (ln ln N)^(2/3)``, pass ``L`` of the
size). The quadratic term absorbs the drift that dominates a short
ladder below the asymptote, and ``leave_one_out`` prices the fit.

``load_ladder`` builds the ``(x, seconds)`` points from a pipeline run,
and ``describe`` renders the result, so the whole "fit the ladder" step
is one CLI call (``velo scaling``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from math import log
from typing import cast

import numpy as np

from velo.store import Store

logger = logging.getLogger(__name__)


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
    # Four points, not three: with one point per coefficient the fit
    # interpolates its data exactly and extrapolates garbage.
    if curvature and len(xs) >= 4:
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


class ScalingError(ValueError):
    """Raised when a ladder cannot be assembled from the store."""


def transform(
    kind: str, config: object | None = None
) -> Callable[[float], float]:
    """Resolve the model that turns a size into a fit coordinate.

    Args:
        kind: ``identity`` (a size that is already the coordinate, which
            makes the fit a power law in the size) or
            ``module:function`` for a project model, resolved against the
            project root.
        config: Project manifest, needed to put the project root on
            ``sys.path`` for a dotted path.

    Returns:
        A callable mapping a size to a coordinate.

    Raises:
        ScalingError: When the model cannot be resolved or returns a
            non-positive coordinate.
    """
    if kind == "identity":

        def identity(size: float) -> float:
            if size <= 0:
                raise ScalingError(f"size must be positive, got {size}")
            return size

        return identity
    if ":" not in kind:
        raise ScalingError(
            f"unknown model {kind!r}: use 'identity' or 'module:function'"
        )
    import sys
    from importlib import import_module

    root = getattr(getattr(config, "workspace", None), "root", None)
    if root is not None and str(root) not in sys.path:
        sys.path.insert(0, str(root))
    module_name, _, attr = kind.partition(":")
    try:
        function = getattr(import_module(module_name), attr)
    except (ImportError, AttributeError) as exc:
        raise ScalingError(f"cannot load model {kind!r}: {exc}") from exc
    if not callable(function):
        raise ScalingError(f"model {kind!r} is not callable")

    def model(size: float) -> float:
        fn = cast(Callable[[float], float], function)
        value = float(fn(size))
        if value <= 0:
            raise ScalingError(
                f"model {kind!r} returned {value} for size {size}"
            )
        return value

    return model


def load_ladder(
    store: Store,
    run_ids: Sequence[int],
    *,
    sizes: Mapping[str, float],
    model: Callable[[float], float],
    sums: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, list[tuple[float, float]]]:
    """Build ``phase -> [(x, seconds)]`` from pipeline runs.

    Samples are averaged per (input, stage) over every run and every
    successful sample, so several campaigns of one configuration can be
    pooled into one ladder.

    Args:
        store: Benchmark store.
        run_ids: Runs to read.
        sizes: Input id -> size. An input without a size cannot be
            placed on the ladder and is reported, not guessed.
        model: Size -> fit coordinate.
        sums: Optional groups: name -> stages to add up into that name
            (a report phase that several stages make up).

    Returns:
        Phase -> points, ordered by size.

    Raises:
        ScalingError: When no input can be placed on the ladder.
    """
    if not run_ids:
        raise ScalingError("no runs given")
    placements = ",".join("?" for _ in run_ids)
    rows = store.conn.execute(
        "SELECT input_id, stage, avg(value) AS mean FROM benchmark_samples"
        f" WHERE run_id IN ({placements}) AND exit_status = 0"
        " AND input_id IS NOT NULL GROUP BY input_id, stage",
        tuple(run_ids),
    ).fetchall()
    by_input: dict[str, dict[str, float]] = {}
    for row in rows:
        stages = by_input.setdefault(str(row["input_id"]), {})
        stages[str(row["stage"])] = float(row["mean"])
    if not by_input:
        raise ScalingError(
            f"runs {list(run_ids)} have no successful pipeline samples"
        )
    missing = [name for name in by_input if name not in sizes]
    if missing:
        raise ScalingError(
            "no size for inputs "
            + ", ".join(sorted(missing))
            + "; pass --size id=N for each"
        )
    keys = sorted({name for values in by_input.values() for name in values})
    ladder: dict[str, list[tuple[float, float]]] = {}
    ordered = sorted(by_input, key=lambda name: sizes[name])
    for name in keys:
        points = [
            (model(sizes[input_id]), by_input[input_id][name])
            for input_id in ordered
            if by_input[input_id].get(name, 0.0) > 0
        ]
        if len(points) >= 2:
            ladder[name] = points
    for group, members in (sums or {}).items():
        points = []
        for input_id in ordered:
            values = by_input[input_id]
            total = sum(values.get(member, 0.0) for member in members)
            if total > 0:
                points.append((model(sizes[input_id]), total))
        if len(points) >= 2:
            ladder[group] = points
    if not ladder:
        raise ScalingError(
            "no phase has two usable rungs; run more inputs or pass --size"
        )
    return ladder


@dataclass(frozen=True)
class LadderReport:
    """A fitted ladder.

    Attributes:
        fits: Phase -> fit.
        shares: Phase -> share of the predicted total at ``target``.
        target: Size the shares were evaluated at.
        errors: Phase -> leave-one-out RMS relative error.
    """

    fits: dict[str, PhaseFit] = field(default_factory=dict)
    shares: dict[str, float] = field(default_factory=dict)
    target: float = 0.0
    errors: dict[str, float] = field(default_factory=dict)


def fit_ladder(
    ladder: Mapping[str, Sequence[tuple[float, float]]],
    model: Callable[[float], float],
    *,
    target_size: float,
    curvature: bool = True,
) -> LadderReport:
    """Fit every phase of a ladder and share them out at a target size.

    Args:
        ladder: Phase -> measured ``(size, seconds)`` points.
        model: Size -> fit coordinate.
        target_size: Size the shares are wanted at (production, usually,
            which is often past the last rung).
        curvature: Include the squared-log term.

    Returns:
        The report.
    """
    fits = fit_phases(ladder, curvature=curvature)
    shares = phase_shares_at(fits, model(target_size))
    return LadderReport(
        fits=fits,
        shares=shares,
        target=target_size,
        errors=leave_one_out(ladder, curvature=curvature),
    )


def describe(report: LadderReport) -> str:
    """Render a fitted ladder as a markdown table."""
    lines = [
        f"| phase | n | slope | share at {report.target:g} | leave-one-out |",
        "| --- | --- | --- | --- | --- |",
    ]
    for phase in sorted(report.fits):
        fit = report.fits[phase]
        error = report.errors.get(phase)
        lines.append(
            f"| {phase} | {fit.n} | {fit.b:0.3f}"
            f" | {report.shares.get(phase, 0.0):0.3%}"
            f" | {'n/a' if error is None else f'{error:0.1%}'} |"
        )
    return "\n".join(lines)
