"""Executing one suite row and turning it into a sample.

A row fails loudly: a non-zero exit or an unparsable metric aborts the
campaign instead of silently producing no sample.
"""

from __future__ import annotations

import logging
import resource
import shlex
import subprocess
import time
from collections.abc import Mapping, Sequence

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
) -> tuple[subprocess.CompletedProcess[str], float, float]:
    env = workspace.child_env(dict(extra_env or {}))
    cpu_before = _child_cpu()
    start = time.monotonic()
    if config.build.mode == "container":
        if not config.run.image:
            raise RunError("[run].image is required in container mode")
        proc = container.run(
            config.run.image,
            " ".join(shlex.quote(arg) for arg in argv),
            workspace=workspace,
            workdir=config.run.container_workdir,
            env=dict(extra_env or {}),
            gpus=gpus,
        )
    else:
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
    wall = time.monotonic() - start
    cpu = max(0.0, _child_cpu() - cpu_before)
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
    args = [
        expand(
            arg,
            threads=threads,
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
            env=workspace.child_env(),
            extra=extra,
        )
        for arg in row.args
    ]
    proc, wall, cpu = _run(workspace, config, tree, [binary, *args], gpus=gpus)
    tail = _tail(proc.stdout or "", proc.stderr or "")
    if proc.returncode != 0:
        raise RunError(f"row {row.name!r} exited {proc.returncode}:\n{tail}")
    try:
        measured = measure(
            metric,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            wall=wall,
            cpu=cpu,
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
