"""Import results from other benchmark tools.

The importers are deliberately small: they read a tool's JSON and
produce runs and samples, so a project that already benchmarks can use
velo's analysis without adopting its build system first.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from velo.store import Store


@dataclass(frozen=True)
class ImportedRun:
    """A run read from an external tool.

    Attributes:
        label: Human-readable source label.
        commit: Source commit recorded on the run.
        samples: ``(stage, seconds)`` pairs.
        implementation: Free-form implementation label.
    """

    label: str
    commit: str = "imported"
    samples: tuple[tuple[str, float], ...] = ()
    implementation: str = "imported"


def _unit_seconds(value: float, unit: str) -> float:
    factors = {
        "ns": 1e-9,
        "us": 1e-6,
        "µs": 1e-6,
        "ms": 1e-3,
        "s": 1.0,
        "sec": 1.0,
    }
    if unit not in factors:
        raise ValueError(f"unknown time unit {unit!r}")
    return value * factors[unit]


def load_hyperfine(path: Path) -> list[ImportedRun]:
    """Read a hyperfine JSON export."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    runs: list[ImportedRun] = []
    for result in data.get("results", []):
        command = str(result.get("command", "unknown"))
        times = [float(t) for t in result.get("times", [])]
        if not times:
            mean = result.get("mean")
            if mean is not None:
                times = [float(mean)]
        runs.append(
            ImportedRun(
                label=command,
                samples=tuple((command, value) for value in times),
            )
        )
    return runs


def load_gbench(path: Path) -> list[ImportedRun]:
    """Read a Google Benchmark JSON export."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    runs: list[ImportedRun] = []
    for bench in data.get("benchmarks", []):
        name = str(bench.get("name", "unknown"))
        unit = str(bench.get("time_unit", "ns"))
        value = bench.get("real_time", bench.get("cpu_time"))
        if value is None:
            continue
        runs.append(
            ImportedRun(
                label=name,
                samples=((name, _unit_seconds(float(value), unit)),),
            )
        )
    return runs


def load_criterion(path: Path) -> list[ImportedRun]:
    """Read criterion ``estimates.json`` files under a directory."""
    files = [path] if path.is_file() else sorted(path.rglob("estimates.json"))
    runs: list[ImportedRun] = []
    for file in files:
        data: dict[str, Any] = json.loads(file.read_text(encoding="utf-8"))
        mean = data.get("mean", {}).get("point_estimate")
        if mean is None:
            continue
        stage = file.parent.parent.name + "/" + file.parent.name
        runs.append(
            ImportedRun(
                label=stage,
                samples=((stage, _unit_seconds(float(mean), "ns")),),
            )
        )
    return runs


LOADERS = {
    "hyperfine": load_hyperfine,
    "gbench": load_gbench,
    "criterion": load_criterion,
}


def import_runs(
    store: Store,
    *,
    project: str,
    runs: list[ImportedRun],
    hardware_id: int,
) -> list[int]:
    """Persist imported runs and their samples.

    Returns:
        The new run ids.
    """
    ids: list[int] = []
    for run in runs:
        run_id = store.insert_run(
            project=project,
            source_commit=run.commit,
            variant=run.label,
            granularity="imported",
            implementation=run.implementation,
            hardware_id=hardware_id,
            status="imported",
            note=f"imported from {run.label}",
        )
        for stage, value in run.samples:
            store.insert_sample(
                run_id=run_id,
                stage=stage,
                binary=run.label,
                value=value,
                wall_seconds=value,
                metric="wall",
                unit="s",
            )
        store.finish_run(run_id, "imported")
        ids.append(run_id)
    return ids
