"""Quiet-host preflight.

A campaign refuses to start when the machine is already busy: forbidden
containers are running, or the CPU is above the configured utilization
limit. The check is a guard against measuring noise, not a scheduler.
Pass ``--force`` to override it (the override is recorded with the run).
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

from velo.config import PreflightConfig

CPU_STAT = Path("/proc/stat")


class PreflightError(RuntimeError):
    """Raised when the machine is not quiet enough to benchmark."""


def running_containers() -> list[str]:
    """Return running container names, or [] when docker is unavailable."""
    try:
        result = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [name for name in result.stdout.splitlines() if name.strip()]


def matching_containers(patterns: tuple[str, ...]) -> list[str]:
    """Return running container names matching any pattern."""
    if not patterns:
        return []
    compiled = [re.compile(p) for p in patterns]
    return sorted(
        name
        for name in running_containers()
        if any(regex.search(name) for regex in compiled)
    )


def _cpu_totals() -> tuple[float, float] | None:
    """Return (idle, total) jiffies from the aggregate /proc/stat line."""
    try:
        line = CPU_STAT.read_text(encoding="utf-8").splitlines()[0]
    except (OSError, IndexError):
        return None
    if not line.startswith("cpu "):
        return None
    fields = [float(value) for value in line.split()[1:]]
    if len(fields) < 5:
        return None
    fields = fields[:8]
    idle = fields[3] + fields[4]
    return idle, sum(fields)


def cpu_busy_percent(sample_seconds: float) -> float | None:
    """Measure aggregate CPU utilization over a short window.

    Args:
        sample_seconds: Sampling window.

    Returns:
        Busy percentage in [0, 100], or None when it cannot be measured.
        Falls back to the one-minute load average when /proc/stat is
        unavailable.
    """
    first = _cpu_totals()
    if first is None:
        try:
            load = os.getloadavg()[0]
        except OSError:
            return None
        cores = os.cpu_count() or 1
        return min(100.0, 100.0 * load / cores)
    time.sleep(sample_seconds)
    second = _cpu_totals()
    if second is None:
        return None
    idle_delta = second[0] - first[0]
    total_delta = second[1] - first[1]
    if total_delta <= 0:
        return None
    busy = 100.0 * (1.0 - idle_delta / total_delta)
    return min(100.0, max(0.0, busy))


def check(config: PreflightConfig, force: bool = False) -> None:
    """Refuse to start when the machine is busy.

    Args:
        config: Preflight configuration.
        force: Explicit override; the caller records it with the run.

    Raises:
        PreflightError: When a forbidden container runs or the CPU is
            above the configured limit and no override is set.
    """
    if not config.require_quiet or force:
        return
    found = matching_containers(config.forbidden_containers)
    if found:
        raise PreflightError(
            "preflight failed: forbidden containers running"
            f" ({', '.join(found)}); stop them or pass --force"
        )
    busy = cpu_busy_percent(config.cpu_sample_seconds)
    if busy is not None and busy > config.max_cpu_percent:
        raise PreflightError(
            f"preflight failed: CPU is {busy:.1f}% busy over"
            f" {config.cpu_sample_seconds:g}s"
            f" (limit {config.max_cpu_percent:g}%); wait for a quiet"
            " machine or pass --force"
        )
