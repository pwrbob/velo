import pytest

from velo.model import Verdict
from velo.stats import (
    bootstrap_prob_b_faster,
    bootstrap_speedup_ci,
    compare,
    compare_paired,
    samples_per_side,
)


def test_faster_variant_wins() -> None:
    a = [10.0, 10.2, 9.8, 10.1, 9.9, 10.0]
    b = [8.0, 8.1, 7.9, 8.2, 8.0, 7.8]
    result = compare(a, b)
    assert result.verdict is Verdict.B_FASTER
    assert result.speedup > 1.0
    assert result.p_value is not None and result.p_value < 0.05


def test_slower_variant_loses() -> None:
    a = [8.0, 8.1, 7.9, 8.2, 8.0, 7.8]
    b = [10.0, 10.2, 9.8, 10.1, 9.9, 10.0]
    assert compare(a, b).verdict is Verdict.B_SLOWER


def test_identical_samples_are_no_diff() -> None:
    samples = [5.0, 5.1, 4.9, 5.0, 5.05]
    assert compare(samples, samples, mde_target=0.05).verdict is Verdict.NO_DIFF


def test_too_few_samples_is_insufficient() -> None:
    assert compare([1.0], [2.0]).verdict is Verdict.INSUFFICIENT_DATA


def test_paired_comparison_uses_inputs() -> None:
    a = {"x": [5.0, 5.1], "y": [10.0, 10.1], "z": [20.0, 20.2]}
    b = {"x": [4.0, 4.1], "y": [8.0, 8.1], "z": [16.0, 16.2]}
    result = compare_paired(a, b)
    assert result.n_a == 3
    assert result.verdict is Verdict.B_FASTER
    assert result.speedup > 1.0


def test_paired_needs_shared_inputs() -> None:
    result = compare_paired({"x": [1.0, 1.0, 1.0]}, {"y": [1.0, 1.0, 1.0]})
    assert result.verdict is Verdict.INSUFFICIENT_DATA


def test_sample_size_shrinks_with_bigger_effect() -> None:
    small = samples_per_side(0.01, 0.05)
    large = samples_per_side(0.05, 0.05)
    assert small > large >= 3


def test_bootstrap_helpers() -> None:
    a = [10.0, 10.2, 9.8, 10.1]
    b = [8.0, 8.1, 7.9, 8.2]
    ci = bootstrap_speedup_ci(a, b, resamples=200)
    assert ci is not None
    point, lo, hi = ci
    assert lo <= point <= hi
    prob = bootstrap_prob_b_faster(a, b, resamples=200)
    assert prob is not None and prob > 0.9


def test_invalid_sample_size_raises() -> None:
    with pytest.raises(ValueError):
        samples_per_side(0.0, 0.1)
