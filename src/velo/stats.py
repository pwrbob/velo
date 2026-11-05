"""Statistical hypothesis testing for benchmark comparisons.

Every comparison reports its minimum detectable effect (MDE): the
smallest true effect the sample could have resolved at the given alpha
and power, via the noncentral-t distribution. A ``no_diff`` whose MDE
exceeds the target is not evidence of a null effect: it is
``underpowered``.

The optional bootstrap helpers are descriptive complements; the
frequentist test remains the verdict of record.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
from scipy import stats

from velo.model import Comparison, Verdict

DEFAULT_ALPHA = 0.05
DEFAULT_POWER = 0.8
DEFAULT_MDE_TARGET_MICRO = 0.01
DEFAULT_MDE_TARGET_PIPELINE = 0.05
MIN_SAMPLES = 3
BOOTSTRAP_SEED = 0


def welch_ttest(a: Sequence[float], b: Sequence[float]) -> float | None:
    """Return the Welch's t-test p-value of samples a vs b.

    Args:
        a: Baseline samples.
        b: Variant samples.

    Returns:
        The two-sided p-value, or None when it cannot be computed.
    """
    if len(a) < MIN_SAMPLES or len(b) < MIN_SAMPLES:
        return None
    result = stats.ttest_ind(a, b, equal_var=False)
    p = float(result.pvalue)  # pyright: ignore[reportAttributeAccessIssue]
    if np.isnan(p):
        return None
    return p


def cohens_d(a: Sequence[float], b: Sequence[float]) -> float:
    """Return Cohen's d of (mean(a) - mean(b)) with pooled SD."""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    va = float(np.var(a, ddof=1))
    vb = float(np.var(b, ddof=1))
    dof = len(a) + len(b) - 2
    pooled = np.sqrt(((len(a) - 1) * va + (len(b) - 1) * vb) / dof)
    if pooled == 0.0:
        return 0.0
    return float((np.mean(a) - np.mean(b)) / pooled)


def _mde_ncp(se: float, df: float, alpha: float, power: float) -> float:
    """MDE of a two-sided t test with standard error ``se``."""
    if se == 0.0:
        return 0.0
    crit = float(stats.t.ppf(1.0 - alpha / 2.0, df))

    def pw(ncp: float) -> float:
        return float(
            stats.nct.sf(crit, df, ncp) + stats.nct.cdf(-crit, df, ncp)
        )

    lo, hi = 0.0, 1.0
    for _ in range(100):
        if pw(hi) >= power:
            break
        hi *= 2.0
    else:
        return float("nan")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if pw(mid) >= power:
            hi = mid
        else:
            lo = mid
    return hi * se


def welch_mde(
    a: Sequence[float],
    b: Sequence[float],
    alpha: float = DEFAULT_ALPHA,
    power: float = DEFAULT_POWER,
) -> float | None:
    """Minimum detectable effect of the Welch test, in sample units."""
    if len(a) < MIN_SAMPLES or len(b) < MIN_SAMPLES:
        return None
    va = float(np.var(a, ddof=1))
    vb = float(np.var(b, ddof=1))
    na, nb = len(a), len(b)
    se = float(np.sqrt(va / na + vb / nb))
    if se == 0.0:
        return 0.0
    df_num = (va / na + vb / nb) ** 2
    df_den = (va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)
    df = df_num / df_den if df_den > 0 else float(na + nb - 2)
    return _mde_ncp(se, df, alpha, power)


def paired_mde(
    log_speedups: Sequence[float],
    alpha: float = DEFAULT_ALPHA,
    power: float = DEFAULT_POWER,
) -> float | None:
    """MDE of the one-sample t test on log-speedups, on the log scale."""
    n = len(log_speedups)
    if n < MIN_SAMPLES:
        return None
    sd = float(np.std(log_speedups, ddof=1))
    se = sd / float(np.sqrt(n))
    return _mde_ncp(se, n - 1, alpha, power)


def log_speedup_ci(
    a: Sequence[float], b: Sequence[float], alpha: float = DEFAULT_ALPHA
) -> tuple[float, float, float] | None:
    """Delta-method CI of log(mean_a/mean_b), on the log scale."""
    if len(a) < 2 or len(b) < 2:
        return None
    ma, mb = float(np.mean(a)), float(np.mean(b))
    if ma <= 0 or mb <= 0:
        return None
    se = float(
        np.sqrt(
            np.var(a, ddof=1) / (len(a) * ma * ma)
            + np.var(b, ddof=1) / (len(b) * mb * mb)
        )
    )
    center = float(np.log(ma / mb))
    z = float(stats.t.ppf(1.0 - alpha / 2.0, len(a) + len(b) - 2))
    return center, center - z * se, center + z * se


def paired_log_speedup_ci(
    a_by_input: Mapping[str, Sequence[float]],
    b_by_input: Mapping[str, Sequence[float]],
    alpha: float = DEFAULT_ALPHA,
) -> tuple[float, float, float] | None:
    """CI of the mean per-input log speedup, on the log scale."""
    inputs = sorted(set(a_by_input) & set(b_by_input))
    ls: list[float] = []
    for key in inputs:
        ma = float(np.mean(a_by_input[key]))
        mb = float(np.mean(b_by_input[key]))
        if ma > 0 and mb > 0:
            ls.append(float(np.log(ma / mb)))
    n = len(ls)
    if n < MIN_SAMPLES:
        return None
    center = float(np.mean(ls))
    se = float(np.std(ls, ddof=1)) / float(np.sqrt(n))
    z = float(stats.t.ppf(1.0 - alpha / 2.0, n - 1))
    return center, center - z * se, center + z * se


def compare(
    a: Sequence[float],
    b: Sequence[float],
    alpha: float = DEFAULT_ALPHA,
    mde_target: float = DEFAULT_MDE_TARGET_MICRO,
) -> Comparison:
    """Compare variant B against baseline A over pooled samples."""
    p = welch_ttest(a, b)
    mean_a = float(np.mean(a)) if len(a) else float("nan")
    mean_b = float(np.mean(b)) if len(b) else float("nan")
    mde = welch_mde(a, b, alpha)
    mde_rel = mde / mean_a if (mde is not None and mean_a > 0) else None
    powered = mde_rel is not None and mde_rel <= mde_target
    if p is None:
        verdict = Verdict.INSUFFICIENT_DATA
    elif p >= alpha:
        verdict = Verdict.NO_DIFF if powered else Verdict.UNDERPOWERED
    elif mean_b < mean_a:
        verdict = Verdict.B_FASTER
    else:
        verdict = Verdict.B_SLOWER
    return Comparison(
        n_a=len(a),
        n_b=len(b),
        mean_a=mean_a,
        mean_b=mean_b,
        stddev_a=float(np.std(a, ddof=1)) if len(a) > 1 else 0.0,
        stddev_b=float(np.std(b, ddof=1)) if len(b) > 1 else 0.0,
        speedup=mean_a / mean_b if mean_b else float("inf"),
        p_value=p,
        cohens_d=cohens_d(a, b),
        alpha=alpha,
        verdict=verdict,
        mde_rel=mde_rel,
        powered=powered,
    )


def compare_paired(
    a_by_input: Mapping[str, Sequence[float]],
    b_by_input: Mapping[str, Sequence[float]],
    alpha: float = DEFAULT_ALPHA,
    mde_target: float = DEFAULT_MDE_TARGET_PIPELINE,
) -> Comparison:
    """Paired comparison across inputs, using per-input log speedups."""
    inputs = sorted(set(a_by_input) & set(b_by_input))
    means_a = [float(np.mean(a_by_input[i])) for i in inputs]
    means_b = [float(np.mean(b_by_input[i])) for i in inputs]
    log_speedups = [
        float(np.log(ma / mb))
        for ma, mb in zip(means_a, means_b, strict=True)
        if ma > 0.0 and mb > 0.0
    ]
    n = len(log_speedups)
    mean_ls = float(np.mean(log_speedups)) if log_speedups else 0.0
    std_ls = float(np.std(log_speedups, ddof=1)) if n > 1 else 0.0
    p: float | None = None
    if n >= MIN_SAMPLES:
        if std_ls == 0.0:
            p = 1.0 if abs(mean_ls) < 1e-12 else 0.0
        else:
            result = stats.ttest_1samp(log_speedups, 0.0)
            p = float(
                result.pvalue  # pyright: ignore[reportAttributeAccessIssue]
            )  # pyright: ignore[reportAttributeAccessIssue]
            if np.isnan(p):
                p = None
    d = mean_ls / std_ls if std_ls else 0.0
    mean_a = float(np.mean(means_a)) if means_a else float("nan")
    mean_b = float(np.mean(means_b)) if means_b else float("nan")
    mde_log = paired_mde(log_speedups, alpha)
    mde_rel = float(np.expm1(mde_log)) if mde_log is not None else None
    powered = mde_rel is not None and mde_rel <= mde_target
    if p is None:
        verdict = Verdict.INSUFFICIENT_DATA
    elif p >= alpha:
        verdict = Verdict.NO_DIFF if powered else Verdict.UNDERPOWERED
    elif mean_ls > 0.0:
        verdict = Verdict.B_FASTER
    else:
        verdict = Verdict.B_SLOWER
    return Comparison(
        n_a=n,
        n_b=n,
        mean_a=mean_a,
        mean_b=mean_b,
        stddev_a=float(np.std(means_a, ddof=1)) if len(means_a) > 1 else 0.0,
        stddev_b=float(np.std(means_b, ddof=1)) if len(means_b) > 1 else 0.0,
        speedup=float(np.exp(mean_ls)) if log_speedups else float("inf"),
        p_value=p,
        cohens_d=d,
        alpha=alpha,
        verdict=verdict,
        mde_rel=mde_rel,
        powered=powered,
    )


def samples_per_side(
    rel_mde: float,
    cv: float,
    alpha: float = DEFAULT_ALPHA,
    power: float = DEFAULT_POWER,
) -> int:
    """Samples per side needed to resolve ``rel_mde`` at a given noise.

    Uses the normal approximation to the two-sample test: with a
    coefficient of variation ``cv`` and a relative effect ``rel_mde``,
    ``n = 2 * (z_alpha/2 + z_power)^2 * cv^2 / rel_mde^2``.

    Args:
        rel_mde: Smallest relative effect worth detecting (e.g. 0.02).
        cv: Coefficient of variation of the measurement (sd / mean).
        alpha: Significance threshold.
        power: Desired power.

    Returns:
        Samples per side, rounded up, at least MIN_SAMPLES.
    """
    if rel_mde <= 0 or cv < 0:
        raise ValueError("rel_mde must be positive and cv non-negative")
    if cv == 0:
        return MIN_SAMPLES
    z_alpha = float(stats.norm.ppf(1.0 - alpha / 2.0))
    z_power = float(stats.norm.ppf(power))
    n = 2.0 * ((z_alpha + z_power) ** 2) * (cv**2) / (rel_mde**2)
    return max(MIN_SAMPLES, int(np.ceil(n)))


def bootstrap_speedup_ci(
    a: Sequence[float],
    b: Sequence[float],
    *,
    resamples: int = 2000,
    alpha: float = DEFAULT_ALPHA,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[float, float, float] | None:
    """Percentile bootstrap CI of the speedup mean_a / mean_b.

    Returns (point, lo, hi) or None when either side is empty.
    """
    if not a or not b:
        return None
    rng = np.random.default_rng(seed)
    arr_a = np.asarray(a, dtype=float)
    arr_b = np.asarray(b, dtype=float)
    point = float(arr_a.mean() / arr_b.mean())
    if arr_b.mean() == 0:
        return None
    ia = rng.integers(0, len(arr_a), size=(resamples, len(arr_a)))
    ib = rng.integers(0, len(arr_b), size=(resamples, len(arr_b)))
    vals = arr_a[ia].mean(axis=1) / arr_b[ib].mean(axis=1)
    lo, hi = np.quantile(vals, [alpha / 2.0, 1.0 - alpha / 2.0])
    return point, float(lo), float(hi)


def bootstrap_prob_b_faster(
    a: Sequence[float],
    b: Sequence[float],
    *,
    resamples: int = 2000,
    seed: int = BOOTSTRAP_SEED,
) -> float | None:
    """Bootstrap probability that B's mean is lower than A's."""
    if not a or not b:
        return None
    rng = np.random.default_rng(seed)
    arr_a = np.asarray(a, dtype=float)
    arr_b = np.asarray(b, dtype=float)
    ia = rng.integers(0, len(arr_a), size=(resamples, len(arr_a)))
    ib = rng.integers(0, len(arr_b), size=(resamples, len(arr_b)))
    return float(np.mean(arr_b[ib].mean(axis=1) < arr_a[ia].mean(axis=1)))
