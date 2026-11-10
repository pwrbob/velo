"""Metric parsers.

A metric turns a finished process into the single number used for
comparisons. Built-in kinds are ``wall``, ``cpu``, ``rss``, and
``regex``; plugins can register more by name through the
``velo.metrics`` entry-point group.

A project may also point a metric at a function in its own tree with a
``module:function`` kind, the same way a phase extractor is addressed.
The function receives the process outcome and returns a value or a
``Measurement``. This keeps a project-specific parser (a tool that
reports CPU seconds per unit of work, say) in the project instead of
forcing a package to be installed.
"""

from __future__ import annotations

import re
from importlib import import_module
from typing import Any

from velo import plugins
from velo.config import Config, MetricConfig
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
    config: Config | None = None,
) -> Measurement:
    """Parse one measurement for a metric definition.

    Args:
        metric: Metric definition from the manifest.
        config: Project manifest, used to resolve a ``module:function``
            kind against the project root.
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
    parser = _load_parser(metric.kind, config)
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


class _FunctionParser:
    """Adapter turning a plain parser function into the plugin shape."""

    def __init__(self, function: Any) -> None:
        self.function = function

    def parse(
        self,
        *,
        stdout: str,
        stderr: str,
        wall: float,
        cpu: float | None,
        returncode: int,
    ) -> object:
        """Call the project function with the outcome keywords it takes."""
        import inspect

        try:
            signature = inspect.signature(self.function)
        except (TypeError, ValueError):
            return self.function(stdout, stderr, wall)
        takes_kwargs = any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in signature.parameters.values()
        )
        available = {
            "stdout": stdout,
            "stderr": stderr,
            "wall": wall,
            "cpu": cpu,
            "returncode": returncode,
        }
        if takes_kwargs:
            return self.function(**available)
        wanted = {name for name in signature.parameters if name in available}
        unknown = sorted(set(signature.parameters) - set(available))
        if unknown:
            raise MetricError(
                f"metric parser requires unsupported argument(s):"
                f" {', '.join(unknown)}"
            )
        return self.function(**{name: available[name] for name in wanted})


def _load_parser(kind: str, config: Config | None) -> Any:
    """Resolve a metric kind: dotted path first, then an entry point."""
    if config is not None and ":" in kind:
        import sys

        root = str(config.workspace.root)
        if root not in sys.path:
            sys.path.insert(0, root)
        module_name, _, attr = kind.partition(":")
        module = import_module(module_name)
        return _FunctionParser(getattr(module, attr))
    return plugins.load("velo.metrics", kind)
