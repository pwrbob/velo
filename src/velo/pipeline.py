"""Whole-program pipeline runs with pluggable phase extraction.

A pipeline run executes the project's own command once per input. The
wall time becomes the ``total`` stage; an optional extractor turns the
run's work products into per-phase seconds.
"""

from __future__ import annotations

import logging
import shlex
import subprocess
from collections.abc import Callable, Mapping
from importlib import import_module

from velo import analyze, build, container, environment, plugins, preflight
from velo.campaign import CampaignResult, serialized_campaign
from velo.config import Config
from velo.interleave import interleave_schedule
from velo.model import Comparison, Variant
from velo.store import Store
from velo.tokens import expand
from velo.workspace import Workspace

logger = logging.getLogger(__name__)

Extractor = Callable[..., Mapping[str, float]]


class PipelineError(RuntimeError):
    """Raised when a pipeline run fails."""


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
) -> tuple[float, int, dict[str, float], str]:
    """Run the pipeline command once.

    Returns:
        (wall seconds, exit code, phase seconds, log tail).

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
            env=workspace.child_env({**config.run.env, **tree.variant.env}),
            extra=extra,
        )
        for token in config.pipeline.command
    ]
    import time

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
        )
    else:
        try:
            proc = subprocess.run(
                args,
                cwd=workspace.root,
                env=workspace.child_env({**config.run.env, **tree.variant.env}),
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
    phases: dict[str, float] = {}
    if extractor is not None and proc.returncode == 0:
        from pathlib import Path

        raw = extractor(
            workdir=Path(tree.tree),
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
        )
        phases = {str(k): float(v) for k, v in raw.items()}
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
                    config.source_repo, tree.sha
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
                )
                if code != 0:
                    raise PipelineError(
                        f"pipeline {label} input {input_id} exited"
                        f" {code}:\n{tail}"
                    )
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
                for phase, seconds in phases.items():
                    store.insert_sample(
                        run_id=run_ids[index],
                        stage=phase,
                        binary="pipeline",
                        value=seconds,
                        cpu_seconds=seconds,
                        input_id=input_id,
                        metric="phase",
                        unit="s",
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
