"""Executing one suite row and turning it into a sample.

A row fails loudly: a non-zero exit or an unparsable metric aborts the
campaign instead of silently producing no sample.
"""

from __future__ import annotations

import logging
import re
import resource
import shlex
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from uuid import uuid4

from velo import container
from velo.build import BuildTree
from velo.config import Config
from velo.metrics import measure
from velo.model import BenchRow, Sample
from velo.tokens import expand
from velo.workspace import Workspace

logger = logging.getLogger(__name__)


class RunError(RuntimeError):
    """Raised when a benchmark row fails."""


def _tail(stdout: str, stderr: str, lines: int = 25) -> str:
    text = (stdout or "") + (stderr or "")
    return "\n".join(text.strip().splitlines()[-lines:])


def _child_cpu() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


_TIME_TOKEN = re.compile(r"(\d+)m([0-9.]+)s")


def _seconds(token: str) -> float | None:
    match = _TIME_TOKEN.fullmatch(token)
    if match is None:
        return None
    return int(match.group(1)) * 60.0 + float(match.group(2))


def _parse_times(text: str) -> float | None:
    """Parse POSIX ``times`` output into child CPU seconds.

    dash prints one line ``shell children``; bash prints two lines
    (shell, then children). Return None when the file is unusable.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    fields = lines[-1].split()
    if len(fields) != 2:
        return None
    if len(lines) > 1:
        left = _seconds(fields[0])
        right = _seconds(fields[1])
        if left is None or right is None:
            return None
        return left + right
    return _seconds(fields[1])


def _parse_wall(text: str) -> float | None:
    """Parse the two nanosecond timestamps written by the wrapper."""
    parts = text.split()
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    start, end = (int(part) for part in parts)
    if end < start:
        return None
    return (end - start) / 1e9


def _container_binary(config: Config, tree: BuildTree, relative: str) -> str:
    root = config.run.build_template.format(
        key=tree.key, sha=tree.sha, threads=""
    )
    return f"{root}/{relative}"


def _run(
    workspace: Workspace,
    config: Config,
    tree: BuildTree,
    argv: Sequence[str],
    *,
    gpus: str | None,
    extra_env: Mapping[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], float, float | None]:
    run_env = {
        **config.run.env,
        **tree.variant.env,
        **dict(extra_env or {}),
    }
    env = workspace.child_env(run_env)
    start = time.monotonic()
    measured_wall: float | None = None
    if config.build.mode == "container":
        if not config.run.image:
            raise RunError("[run].image is required in container mode")
        run_dir = workspace.tmp_dir / f"run-{uuid4().hex}"
        run_dir.mkdir(parents=True, exist_ok=True)
        container_dir = f"/scratch/{run_dir.name}"
        times_file = f"{container_dir}/times.txt"
        wall_file = f"{container_dir}/wall.txt"
        command = " ".join(shlex.quote(arg) for arg in argv)
        script = (
            f"mkdir -p {shlex.quote(container_dir)}; "
            f"start=$(date +%s%N 2>/dev/null); "
            f"{command}; rc=$?; "
            f"end=$(date +%s%N 2>/dev/null); "
            f"times > {shlex.quote(times_file)} 2>&1; "
            f'printf \'%s %s\\n\' "$start" "$end" >'
            f" {shlex.quote(wall_file)}; exit $rc"
        )
        try:
            proc = container.run(
                config.run.image,
                script,
                workspace=workspace,
                workdir=config.run.container_workdir,
                env=run_env,
                gpus=gpus,
                docker_args=config.run.docker_args,
                extra_volumes=config.run.extra_volumes,
            )
            times_path = run_dir / "times.txt"
            cpu = (
                _parse_times(times_path.read_text(encoding="utf-8"))
                if times_path.is_file()
                else None
            )
            wall_path = run_dir / "wall.txt"
            measured_wall = (
                _parse_wall(wall_path.read_text(encoding="utf-8"))
                if wall_path.is_file()
                else None
            )
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)
    else:
        cpu_before = _child_cpu()
        try:
            proc = subprocess.run(
                list(argv),
                cwd=workspace.root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            raise RunError(f"cannot execute {argv[0]!r}: {exc}") from exc
        cpu = max(0.0, _child_cpu() - cpu_before)
    wall = (
        measured_wall if measured_wall is not None else time.monotonic() - start
    )
    return proc, wall, cpu


def run_once(
    workspace: Workspace,
    config: Config,
    tree: BuildTree,
    row: BenchRow,
    *,
    threads: int,
    inputs: Mapping[str, str] | None = None,
    fixtures: Mapping[str, str] | None = None,
    gpus: str | None = None,
) -> Sample:
    """Run one row once and parse its metric.

    Args:
        workspace: Project workspace.
        config: Project manifest.
        tree: Built variant.
        row: Row definition.
        threads: Value for ``@THREADS@``.
        inputs: Values for ``@INPUT:<id>@``.
        fixtures: Values for ``@FIXTURE:<name>@``.
        gpus: Optional container GPU spec.

    Returns:
        The parsed sample.

    Raises:
        RunError: On a missing binary, non-zero exit, or bad metric.
    """
    metric = config.metric(row.metric)
    if config.build.mode == "container":
        binary = _container_binary(config, tree, row.binary)
    else:
        binary = str(tree.binary(row.binary))
        if not tree.binary(row.binary).is_file():
            raise RunError(f"row {row.name!r}: binary not found: {binary}")
    extra = {
        name: value.format(key=tree.key, sha=tree.sha, threads=threads)
        for name, value in config.run.tokens.items()
    }
    extra["FLAGS"] = tree.variant.build_flags or config.build.flags
    args = [
        expand(
            arg,
            threads=threads,
            scratch=(
                container.CONTAINER_SCRATCH_MOUNT
                if config.recipe_for(tree.variant).mode == "container"
                else str(workspace.tmp_dir)
            ),
            src=(
                config.run.src_template.format(key=tree.key, sha=tree.sha)
                if config.build.mode == "container"
                else str(tree.src)
            ),
            build=(
                config.run.build_template.format(key=tree.key, sha=tree.sha)
                if config.build.mode == "container"
                else str(tree.tree)
            ),
            inputs=inputs,
            fixtures=fixtures,
            env=workspace.child_env({**config.run.env, **tree.variant.env}),
            extra=extra,
        )
        for arg in row.args
    ]
    proc, wall, cpu = _run(workspace, config, tree, [binary, *args], gpus=gpus)
    tail = _tail(proc.stdout or "", proc.stderr or "")
    if proc.returncode not in row.ok_exit:
        raise RunError(
            f"row {row.name!r} exited {proc.returncode}"
            f" (allowed: {row.ok_exit}):\n{tail}"
        )
    try:
        measured = measure(
            metric,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            wall=wall,
            cpu=cpu,
            config=config,
        )
    except Exception as exc:
        raise RunError(f"row {row.name!r}: {exc}\n{tail}") from exc
    return Sample(
        stage=row.name,
        value=measured.value,
        unit=measured.unit,
        wall=wall,
        cpu=cpu,
        metric=row.metric,
        exit_code=proc.returncode,
        log_tail=tail,
    )
