"""Core value objects shared by every velo layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Verdict(StrEnum):
    """Outcome of comparing variant B against baseline A."""

    B_FASTER = "b_faster"
    B_SLOWER = "b_slower"
    NO_DIFF = "no_diff"
    UNDERPOWERED = "underpowered"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass(frozen=True)
class Comparison:
    """Statistics of one A/B comparison over a stage's samples.

    Attributes:
        n_a: Sample count of baseline A (inputs for pipeline runs).
        n_b: Sample count of variant B (inputs for pipeline runs).
        mean_a: Mean of A.
        mean_b: Mean of B.
        stddev_a: Sample standard deviation of A.
        stddev_b: Sample standard deviation of B.
        speedup: mean_a / mean_b; greater than one means B is faster.
        p_value: Two-sided p-value; None when not computable.
        cohens_d: Pooled-SD effect size of (mean_a - mean_b).
        alpha: Significance threshold used for the verdict.
        verdict: The decision.
        mde_rel: Minimum detectable effect at the configured power,
            relative to mean_a; None when not computable.
        powered: True when mde_rel is at most the target.
    """

    n_a: int
    n_b: int
    mean_a: float
    mean_b: float
    stddev_a: float
    stddev_b: float
    speedup: float
    p_value: float | None
    cohens_d: float
    alpha: float
    verdict: Verdict
    mde_rel: float | None = None
    powered: bool = False


@dataclass(frozen=True)
class BenchRow:
    """One benchmark definition from a suite file.

    Attributes:
        name: Row name, also the stage name of its samples.
        binary: Executable path relative to the build tree.
        args: Argument list, possibly containing @TOKENS@.
        phase: Pipeline phase the row belongs to.
        regime: Parameter regime the row exercises.
        metric: Metric name (key in the manifest's metrics table).
        mde: Optional MDE target override for this row.
        guard: Mark a row that must not regress.
        ok_exit: Exit codes that count as success (default: only 0).
    """

    name: str
    binary: str
    args: tuple[str, ...] = ()
    phase: str | None = None
    regime: str = "small"
    metric: str = "wall"
    mde: float | None = None
    guard: bool = False
    ok_exit: tuple[int, ...] = (0,)


@dataclass(frozen=True)
class Variant:
    """A buildable variant: a ref plus the flags and env that define it.

    Attributes:
        ref: Git ref in the project's source repository.
        label: Human-readable variant name.
        build_flags: Extra build flags; part of the build key.
        env: Extra environment variables; part of the build key.
        source_repo: Optional git checkout to resolve ``ref`` in, relative
            to the project root. When None, ``[project].source_repo`` is
            used. Part of the build key, so one campaign may compare
            variants built from different checkouts.
        recipe: Optional name of a ``[build.recipes]`` entry. When None
            the variant is built with ``[build]``. A different recipe
            means a different toolchain, so it is part of the build key.
    """

    ref: str
    label: str
    build_flags: str = ""
    env: dict[str, str] = field(default_factory=dict)
    source_repo: str | None = None
    recipe: str | None = None


@dataclass(frozen=True)
class Measurement:
    """A parsed sample value and its unit."""

    value: float
    unit: str


@dataclass(frozen=True)
class Sample:
    """One executed repetition of one stage.

    Attributes:
        stage: Row name.
        value: The metric value used for comparisons.
        unit: Unit of value.
        wall: Wall-clock seconds of the whole process.
        cpu: CPU seconds (children included); None when unavailable.
        metric: Metric name.
        exit_code: Process exit status.
        log_tail: Last lines of combined output, for failure reports.
        throughput: Optional throughput recorded alongside the value.
    """

    stage: str
    value: float
    unit: str
    wall: float
    cpu: float | None
    metric: str
    exit_code: int = 0
    log_tail: str = ""
    throughput: float | None = None


@dataclass(frozen=True)
class PhaseResult:
    """Output of one whole-program pipeline run."""

    wall: float
    exit_code: int
    phases: dict[str, float]
    log_tail: str = ""
