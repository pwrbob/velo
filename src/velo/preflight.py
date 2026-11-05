"""Quiet-host preflight.

Projects name the container patterns that must not be running during a
campaign. The default is no patterns: a generic harness does not guess
what else is "important" on the machine.
"""

from __future__ import annotations

import re
import subprocess

from velo.config import PreflightConfig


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


def check(config: PreflightConfig, allow_shared: bool = False) -> None:
    """Refuse to start when a forbidden container is running.

    Args:
        config: Preflight configuration.
        allow_shared: Explicit override; the caller records it.

    Raises:
        PreflightError: When the machine is busy and no override is set.
    """
    if not config.require_quiet or allow_shared:
        return
    found = matching_containers(config.forbidden_containers)
    if found:
        raise PreflightError(
            "preflight failed: forbidden containers running"
            f" ({', '.join(found)}); stop them or pass"
            " --allow-shared-host"
        )
