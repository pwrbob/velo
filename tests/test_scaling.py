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
