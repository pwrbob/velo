from __future__ import annotations

import pytest

from velo import preflight
from velo.config import PreflightConfig


def test_quiet_machine_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "matching_containers", lambda patterns: [])
    monkeypatch.setattr(preflight, "cpu_busy_percent", lambda seconds: 2.0)
    preflight.check(PreflightConfig())


def test_busy_cpu_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "matching_containers", lambda patterns: [])
    monkeypatch.setattr(preflight, "cpu_busy_percent", lambda seconds: 75.0)
    with pytest.raises(preflight.PreflightError, match="CPU is"):
        preflight.check(PreflightConfig(max_cpu_percent=10.0))


def test_busy_container_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        preflight, "matching_containers", lambda patterns: ["worker-1"]
    )
    with pytest.raises(preflight.PreflightError, match="worker-1"):
        preflight.check(PreflightConfig(forbidden_containers=("worker",)))


def test_force_bypasses_every_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        preflight, "matching_containers", lambda patterns: ["worker-1"]
    )
    monkeypatch.setattr(preflight, "cpu_busy_percent", lambda seconds: 99.0)
    preflight.check(PreflightConfig(), force=True)


def test_require_quiet_false_disables_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(preflight, "cpu_busy_percent", lambda seconds: 99.0)
    preflight.check(PreflightConfig(require_quiet=False))


def test_cpu_measurement_is_bounded() -> None:
    value = preflight.cpu_busy_percent(0.02)
    assert value is None or 0.0 <= value <= 100.0
