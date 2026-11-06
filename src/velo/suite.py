"""Parsing of benchmark suite files.

One line per row::

    name = <binary> <args...> [| key=value ...]

Blank lines and lines starting with ``#`` are ignored. Tokens such as
``@SRC@`` and ``@THREADS@`` are expanded by the runner, not here.

Recognized tags:

- ``phase=<name>``: pipeline phase the row belongs to.
- ``regime=<small|large>``: parameter regime (default ``small``).
- ``metric=<name>``: metric key from the manifest (default ``wall``).
- ``mde=<fraction>``: per-row MDE target in (0, 1).
- ``guard``: mark the row as a regression guard.

Tags never change how a row runs; they drive analysis and policy.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import cast

from velo.model import BenchRow

TAG_KEYS = ("phase", "regime", "metric", "mde", "guard", "ok_exit")


class SuiteError(ValueError):
    """Raised for a malformed suite file."""


def _parse_tags(
    text: str,
    *,
    where: str,
    metrics: Mapping[str, object] | None,
    regimes: tuple[str, ...],
) -> dict[str, object]:
    tags: dict[str, object] = {}
    for token in text.split():
        if token == "guard":
            tags["guard"] = True
            continue
        key, sep, value = token.partition("=")
        if not sep or not key or not value:
            raise SuiteError(f"{where}: bad tag {token!r}")
        if key not in TAG_KEYS:
            raise SuiteError(f"{where}: unknown tag {key!r}")
        if key in tags:
            raise SuiteError(f"{where}: duplicate tag {key!r}")
        if key == "regime":
            if value not in regimes:
                raise SuiteError(
                    f"{where}: regime must be one of {list(regimes)}"
                )
            tags[key] = value
        elif key == "metric":
            if metrics is not None and value not in metrics:
                raise SuiteError(
                    f"{where}: unknown metric {value!r};"
                    f" defined: {sorted(metrics)}"
                )
            tags[key] = value
        elif key == "ok_exit":
            try:
                codes = tuple(int(part) for part in value.split(",") if part)
            except ValueError as exc:
                raise SuiteError(f"{where}: bad ok_exit {value!r}") from exc
            if not codes:
                raise SuiteError(f"{where}: ok_exit must list codes")
            tags[key] = codes
        elif key == "mde":
            try:
                target = float(value)
            except ValueError as exc:
                raise SuiteError(f"{where}: bad mde {value!r}") from exc
            if not 0.0 < target < 1.0:
                raise SuiteError(f"{where}: mde must be in (0, 1)")
            tags[key] = target
        else:
            tags[key] = value
    return tags


def parse_suite(
    text: str,
    *,
    metrics: Mapping[str, object] | None = None,
    regimes: tuple[str, ...] = ("small", "large"),
    source: str = "suite.rc",
) -> list[BenchRow]:
    """Parse suite file content into rows.

    Args:
        text: File content.
        metrics: Known metric names for validation; None skips the check.
        regimes: Allowed regime names.
        source: File name used in error messages.

    Returns:
        The rows in file order.

    Raises:
        SuiteError: On a malformed line or tag block.
    """
    rows: list[BenchRow] = []
    seen: set[str] = set()
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        where = f"{source} line {lineno}"
        command, pipe, tagtext = line.partition("|")
        name, sep, rest = command.partition("=")
        if not sep:
            raise SuiteError(f"{where}: expected 'name = command'")
        name = name.strip()
        if not name:
            raise SuiteError(f"{where}: empty row name")
        if name in seen:
            raise SuiteError(f"{where}: duplicate row {name!r}")
        seen.add(name)
        parts = rest.split()
        if not parts:
            raise SuiteError(f"{where}: row {name!r} has no command")
        tags = (
            _parse_tags(
                tagtext.strip(),
                where=where,
                metrics=metrics,
                regimes=regimes,
            )
            if pipe
            else {}
        )
        rows.append(
            BenchRow(
                name=name,
                binary=parts[0],
                args=tuple(parts[1:]),
                phase=str(tags["phase"]) if "phase" in tags else None,
                regime=str(tags.get("regime", "small")),
                metric=str(tags.get("metric", "wall")),
                mde=float(cast(float, tags["mde"])) if "mde" in tags else None,
                guard=bool(tags.get("guard", False)),
                ok_exit=cast(tuple[int, ...], tags.get("ok_exit", (0,))),
            )
        )
    if not rows:
        raise SuiteError(f"{source}: no benchmark rows")
    return rows


def load_suite(
    path: Path,
    *,
    metrics: Mapping[str, object] | None = None,
    regimes: tuple[str, ...] = ("small", "large"),
) -> list[BenchRow]:
    """Load and parse a suite file."""
    return parse_suite(
        path.read_text(encoding="utf-8"),
        metrics=metrics,
        regimes=regimes,
        source=path.name,
    )
