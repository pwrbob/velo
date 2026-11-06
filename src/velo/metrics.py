"""Metric parsers.

A metric turns a finished process into the single number used for
comparisons. Built-in kinds are ``wall``, ``cpu``, ``rss``, and
``regex``; plugins can register more by name through the
``velo.metrics`` entry-point group.
"""

from __future__ import annotations

import re

from velo import plugins
from velo.config import MetricConfig
from velo.model import Measurement

RSS_RE = re.compile(r"Maximum resident set size \(kbytes\):\s*(\d+)")


class MetricError(RuntimeError):
    """Raised when a metric cannot be parsed from a run's output."""


def _regex(metric: MetricConfig, stdout: str, stderr: str) -> Measurement:
    text = stdout + "\n" + stderr
    match = re.search(metric.regex or "", text, re.MULTILINE)
    if match is None:
        raise MetricError(
            f"metric {metric.name!r}: pattern {metric.regex!r} not found"
        )
    try:
        value = float(match.group(metric.group))
    except (IndexError, ValueError) as exc:
        raise MetricError(
            f"metric {metric.name!r}: group {metric.group} is not a number"
        ) from exc
    return Measurement(value=value, unit=metric.unit)


def measure(
    metric: MetricConfig,
    *,
    stdout: str,
    stderr: str,
    wall: float,
    cpu: float | None,
) -> Measurement:
    """Parse one measurement for a metric definition.

    Args:
        metric: Metric definition from the manifest.
        stdout: Captured standard output.
        stderr: Captured standard error.
        wall: Wall seconds of the process.
        cpu: CPU seconds of the process.

    Returns:
        The measured value and its unit.

    Raises:
        MetricError: When the value cannot be parsed.
    """
    if metric.kind == "wall":
        return Measurement(value=wall, unit=metric.unit or "s")
    if metric.kind == "cpu":
        if cpu is None:
            raise MetricError(
                f"metric {metric.name!r}: CPU time is unavailable for"
                " this run"
            )
        return Measurement(value=cpu, unit=metric.unit or "s")
    if metric.kind == "rss":
        match = RSS_RE.search(stderr)
        if match is None:
            raise MetricError(f"metric {metric.name!r}: no RSS line in stderr")
        return Measurement(
            value=float(match.group(1)), unit=metric.unit or "KiB"
        )
    if metric.kind == "regex":
        return _regex(metric, stdout, stderr)
    parser = plugins.load("velo.metrics", metric.kind)
    parsed = parser.parse(
        stdout=stdout,
        stderr=stderr,
        wall=wall,
        cpu=cpu,
        returncode=0,
    )
    if isinstance(parsed, Measurement):
        return parsed
    value, unit = parsed
    return Measurement(value=float(value), unit=str(unit))
