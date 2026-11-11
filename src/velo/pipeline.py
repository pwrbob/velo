"""Whole-program pipeline runs with pluggable phase extraction.

A pipeline run executes the project's own command once per input. The
wall time becomes the ``total`` stage; an optional extractor turns the
run's work products into per-phase seconds.

Extractors receive keyword arguments and are called with only the ones
they declare, so an extractor can stay minimal (``workdir``) or take the
full context (``input_id``, ``run_dir``, ``tree``, ``config``,
``workspace``, ``stdout``, ``stderr``). Each run gets a private scratch
directory, so interleaved variants and inputs never share ``/tmp``
inside the container.

An extractor may return plain numbers (seconds) or, per phase, a mapping
with any of ``seconds``, ``cpu_seconds``, ``wall_seconds``,
``throughput``, ``metric`` and ``unit``. Returning a mapping lets a
phase report a side channel such as relations found per second without
inventing a stage for it.
"""

from __future__ import annotations

import inspect
import logging
import shlex
import subprocess
from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import uuid4

from velo import analyze, build, container, environment, plugins, preflight
from velo.campaign import CampaignResult, serialized_campaign
from velo.config import Config
from velo.interleave import interleave_schedule
from velo.model import Comparison, Variant
from velo.store import Store
from velo.tokens import expand
from velo.workspace import Workspace

logger = logging.getLogger(__name__)

Extractor = Callable[..., Mapping[str, Any]]


class PipelineError(RuntimeError):
    """Raised when a pipeline run fails."""


class PhaseValue:
    """One extracted phase measurement.

    Attributes:
        value: The number used for statistics.
        cpu_seconds: CPU seconds of the phase, when known.
        wall_seconds: Wall seconds of the phase, when known.
        throughput: Optional throughput side channel.
        metric: Metric name recorded with the sample.
        unit: Unit of ``value``.
    """

    __slots__ = (
        "cpu_seconds",
        "metric",
        "throughput",
        "unit",
        "value",
        "wall_seconds",
    )

    def __init__(
        self,
        value: float,
        *,
        cpu_seconds: float | None = None,
        wall_seconds: float | None = None,
        throughput: float | None = None,
        metric: str = "phase",
        unit: str = "s",
    ) -> None:
        self.value = value
        self.cpu_seconds = cpu_seconds
        self.wall_seconds = wall_seconds
        self.throughput = throughput
        self.metric = metric
        self.unit = unit


def _normalise_phases(raw: Mapping[str, Any]) -> dict[str, PhaseValue]:
    """Accept numbers or per-phase mappings from an extractor."""
    phases: dict[str, PhaseValue] = {}
    for name, item in raw.items():
        key = str(name)
        if isinstance(item, Mapping):
            cpu = item.get("cpu_seconds", item.get("seconds"))
            wall = item.get("wall_seconds")
            value = item.get("value", cpu if cpu is not None else wall)
            if value is None:
                raise PipelineError(
                    f"phase {key!r}: extractor returned no value"
                )
            phases[key] = PhaseValue(
                float(value),
                cpu_seconds=None if cpu is None else float(cpu),
                wall_seconds=None if wall is None else float(wall),
                throughput=(
                    None
                    if item.get("throughput") is None
                    else float(item["throughput"])
                ),
                metric=str(item.get("metric", "phase")),
                unit=str(item.get("unit", "s")),
            )
        else:
            phases[key] = PhaseValue(float(item), cpu_seconds=float(item))
    return phases


def _call_extractor(
    extractor: Extractor, **available: Any
) -> Mapping[str, Any]:
    """Call an extractor with the context keywords it declares."""
    try:
        signature = inspect.signature(extractor)
    except (TypeError, ValueError):
        return extractor(**available)
    takes_kwargs = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )
    if takes_kwargs:
        return extractor(**available)
    wanted = {name for name in signature.parameters if name in available}
    unknown = sorted(set(signature.parameters) - set(available))
    if unknown:
        raise PipelineError(
            f"phase extractor requires unsupported argument(s):"
            f" {', '.join(unknown)}"
        )
    return extractor(**{name: available[name] for name in wanted})


def _load_extractor(spec: str | None, config: Config) -> Extractor | None:
    """Load a dotted-path extractor or an entry-point one."""
    if spec and ":" in spec:
        import sys

        project_root = str(config.workspace.root)
        if project_root not in sys.path:
            sys.path.insert(0, project_root)
        module_name, _, attr = spec.partition(":")
        module = import_module(module_name)
        return getattr(module, attr)
    if spec:
        return plugins.load("velo.phases", spec)
    return None


def _workdir(config: Config, tree: build.BuildTree) -> str:
    if config.pipeline.workdir:
        return config.pipeline.workdir
    return (
        config.run.build_template.format(key=tree.key, sha=tree.sha)
        if config.build.mode == "container"
        else str(tree.tree)
    )


def run_pipeline_once(
    workspace: Workspace,
    config: Config,
    tree: build.BuildTree,
    *,
    inputs: Mapping[str, str],
    threads: int,
    gpus: str | None = None,
    input_id: str | None = None,
) -> tuple[float, int, dict[str, PhaseValue], str]:
    """Run the pipeline command once.

    Args:
        workspace: Project workspace.
        config: Project manifest.
        tree: Built variant.
        inputs: Values for ``@INPUT:<id>@``.
        threads: Value for ``@THREADS@``.
        gpus: Optional container GPU spec.
        input_id: Input identifier, passed to the extractor.

    Returns:
        (wall seconds, exit code, phases, log tail).

    Raises:
        PipelineError: When no command is configured or it cannot start.
    """
    if not config.pipeline.command:
        raise PipelineError("[pipeline].command is not configured")
    extra = {
        name: value.format(key=tree.key, sha=tree.sha, threads=threads)
        for name, value in config.run.tokens.items()
    }
    extra["FLAGS"] = tree.variant.build_flags or config.build.flags
    args = [
        expand(
            token,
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
            current_input=next(iter(inputs.values()), None),
            env=workspace.child_env({**config.run.env, **tree.variant.env}),
            extra=extra,
        )
        for token in config.pipeline.command
    ]
    import time

    scratch = f"pipeline-{uuid4().hex}"
    # In container mode the child sees /scratch/tmp/<scratch>; on the host
    # that is <state>/tmp/tmp/<scratch>. Local mode points TMPDIR straight
    # at the directory it creates.
    run_dir = (
        workspace.tmp_dir / "tmp" / scratch
        if config.build.mode == "container"
        else workspace.tmp_dir / scratch
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    if config.build.mode == "container":
        if not config.run.image:
            raise PipelineError("[run].image is required in container mode")
        proc = container.run(
            config.run.image,
            " ".join(shlex.quote(arg) for arg in args),
            workspace=workspace,
            workdir=_workdir(config, tree),
            env={**config.run.env, **tree.variant.env},
            gpus=gpus,
            docker_args=config.run.docker_args,
            extra_volumes=config.run.extra_volumes,
            scratch=scratch,
        )
    else:
        child_env = workspace.child_env({**config.run.env, **tree.variant.env})
        child_env["TMPDIR"] = str(run_dir)
        child_env["TEMP"] = str(run_dir)
        child_env["TMP"] = str(run_dir)
        try:
            proc = subprocess.run(
                args,
                cwd=workspace.root,
                env=child_env,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            raise PipelineError(f"cannot run pipeline: {exc}") from exc
    wall = time.monotonic() - start
    tail = "\n".join(
        ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()[-20:]
    )
    extractor = _load_extractor(config.phases.extractor, config)
    phases: dict[str, PhaseValue] = {}
    if extractor is not None and proc.returncode == 0:
        raw = _call_extractor(
            extractor,
            workdir=Path(tree.tree),
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            input_id=input_id,
            run_dir=run_dir,
            tree=tree,
            config=config,
            workspace=workspace,
            container_workdir=(
                _workdir(config, tree)
                if config.build.mode == "container"
                else None
            ),
            scratch=(
                f"/scratch/tmp/{scratch}"
                if config.build.mode == "container"
                else str(run_dir)
            ),
        )
        phases = _normalise_phases(raw)
    return wall, proc.returncode, phases, tail


@serialized_campaign
def run_pipeline_campaign(
    store: Store,
    config: Config,
    *,
    variants: list[Variant],
    inputs: Mapping[str, str],
    rounds: int = 1,
    reps: int = 1,
    threads: int = 1,
    note: str | None = None,
    force: bool = False,
    gpus: str | None = None,
    implementation: str = "",
    input_set_version: str | None = None,
) -> CampaignResult:
    """Run a pipeline campaign over a set of inputs.

    Every (input, variant) pair is executed once per rep; the ``total``
    stage stores wall seconds and extracted phases store their own
    seconds.
    """
    if len(variants) < 2:
        raise ValueError("a pipeline campaign needs a baseline and a variant")
    if not inputs:
        raise ValueError("a pipeline campaign needs at least one input")
    preflight.check(config.preflight, force)
    workspace = config.workspace
    workspace.ensure()
    trees = [
        build.ensure_built(workspace, config, variant) for variant in variants
    ]
    probes = plugins.load_all("velo.probes")
    identity = environment.host_identity()
    hardware = store.hardware_id(
        hostname=str(identity["hostname"]),
        cpu_model=str(identity["cpu_model"]),
        cpu_cores=int(identity["cpu_cores"]),
        ram_bytes=identity["ram_bytes"],
        gpus_json=str(identity["gpus_json"]),
    )
    run_ids: list[int] = []
    for variant, tree in zip(variants, trees, strict=True):
        run_ids.append(
            store.insert_run(
                project=config.project.name,
                source_commit=tree.sha,
                variant=variant.label,
                implementation=implementation,
                granularity="pipeline",
                bench_image_digest=(
                    container.image_digest(config.run.image)
                    if config.build.mode == "container" and config.run.image
                    else ""
                ),
                build_flags=variant.build_flags or config.build.flags,
                config_hash=config.config_hash,
                hardware_id=hardware,
                environment=environment.machine_state_json(
                    probes,
                    config_hash=config.config_hash,
                    variant=variant.label,
                    build_key=tree.key,
                    forced=force,
                ),
                input_set_version=input_set_version,
                note=note,
                commit_authored_at=build.commit_time(
                    tree.repo or config.repo_for(variant), tree.sha
                ),
            )
        )
    labels = [variant.label for variant in variants]
    by_label = {
        variant.label: (index, tree)
        for index, (variant, tree) in enumerate(
            zip(variants, trees, strict=True)
        )
    }
    warmed: dict[tuple[str, str], int] = {}
    try:
        for label, _round, _rep in interleave_schedule(
            rounds, reps, tuple(labels)
        ):
            index, tree = by_label[label]
            for input_id, path in sorted(inputs.items()):
                wall, code, phases, tail = run_pipeline_once(
                    workspace,
                    config,
                    tree,
                    inputs={input_id: path},
                    threads=threads,
                    gpus=gpus,
                    input_id=input_id,
                )
                if code != 0:
                    raise PipelineError(
                        f"pipeline {label} input {input_id} exited"
                        f" {code}:\n{tail}"
                    )
                # Warm-up applies only to a run short enough that its
                # one-off cost dominates the sample; repeating a long
                # factorization would waste the bulk of the campaign's
                # wall time for a cost that is noise at that scale.
                key = (tree.key, input_id)
                remaining = warmed.get(key, config.run.warmup)
                if remaining > 0 and wall <= config.run.warmup_below:
                    logger.info(
                        "warm-up %s input %s: %.1f s <= %.1f s (discarded)",
                        label,
                        input_id,
                        wall,
                        config.run.warmup_below,
                    )
                    warmed[key] = remaining - 1
                    continue
                if remaining > 0:
                    logger.info(
                        "no warm-up for %s input %s: %.1f s > %.1f s",
                        label,
                        input_id,
                        wall,
                        config.run.warmup_below,
                    )
                warmed[key] = 0
                store.insert_sample(
                    run_id=run_ids[index],
                    stage="total",
                    binary="pipeline",
                    value=wall,
                    wall_seconds=wall,
                    input_id=input_id,
                    metric="wall",
                    unit="s",
                )
                for phase, measured in phases.items():
                    store.insert_sample(
                        run_id=run_ids[index],
                        stage=phase,
                        binary="pipeline",
                        value=measured.value,
                        wall_seconds=measured.wall_seconds,
                        cpu_seconds=measured.cpu_seconds,
                        throughput=measured.throughput,
                        input_id=input_id,
                        metric=measured.metric,
                        unit=measured.unit,
                    )
    except Exception:
        for run_id in run_ids:
            store.finish_run(run_id, "failed")
        raise
    for run_id in run_ids:
        store.finish_run(run_id, "finished")
    stage_meta = {
        "total": analyze.StageMeta(phase="pipeline", direction="lower"),
    }
    for phase in config.phases.order:
        stage_meta[phase] = analyze.StageMeta(
            phase="pipeline", direction="lower"
        )
    comparisons: dict[str, dict[str, Comparison]] = {}
    for index, variant in enumerate(variants[1:], start=1):
        comparisons[variant.label] = analyze.compare_runs(
            store,
            run_ids[0],
            run_ids[index],
            stage_meta=stage_meta,
            mde_micro=config.policy.mde_micro,
            mde_pipeline=config.policy.mde_pipeline,
        )
    return CampaignResult(
        runs=run_ids,
        trees={
            variant.label: tree.key
            for variant, tree in zip(variants, trees, strict=True)
        },
        comparisons=comparisons,
    )
