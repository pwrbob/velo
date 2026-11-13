"""The campaign driver: build variants, run them interleaved, compare.

One campaign executes a suite over two or more variants in interleaved
rounds, persists every sample, and writes one comparison per stage
against the baseline.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from velo import (
    analyze,
    build,
    container,
    environment,
    plugins,
    preflight,
    runner,
)
from velo.config import Config
from velo.fixtures import FixtureError, FixtureSpec, ensure_fixture
from velo.interleave import interleave_schedule
from velo.model import BenchRow, Comparison, Variant
from velo.store import Store
from velo.workspace import Workspace

logger = logging.getLogger(__name__)


@dataclass
class CampaignResult:
    """Identifiers produced by one campaign.

    Attributes:
        runs: Run id per variant, aligned with the input variant list.
        trees: Build key per variant label.
        comparisons: Baseline label -> (stage -> comparison) for every
            non-baseline variant.
    """

    runs: list[int]
    trees: dict[str, str] = field(default_factory=dict)
    comparisons: dict[str, dict[str, Comparison]] = field(default_factory=dict)


def _row_params(rows: list[BenchRow], config: Config) -> dict[str, object]:
    return {
        row.name: {
            "phase": row.phase,
            "regime": row.regime,
            "metric": row.metric,
            "direction": config.metric(row.metric).direction,
            "mde": row.mde,
            "guard": row.guard,
        }
        for row in rows
    }


def _sampled_run(
    workspace: Workspace,
    config: Config,
    tree: build.BuildTree,
    row: BenchRow,
    *,
    warmed: dict[tuple[str, str], int],
    threads: int,
    inputs: Mapping[str, str] | None,
    fixtures: Mapping[str, str] | None,
    gpus: str | None,
) -> runner.Sample:
    """Run one row, discarding a cold short run if warm-up is configured.

    Warm-up only makes sense for a *short* run, where a one-off cost
    (building a cache, faulting an input into page cache) is a large
    fraction of the sample, and re-running a fraction of a second is
    cheap. For a run that takes minutes the one-off cost is noise and
    repeating it wastes hours, so an execution longer than
    ``[run].warmup_below`` is kept as a sample instead of discarded.

    Args:
        workspace: Project workspace.
        config: Project manifest.
        tree: Built variant.
        row: Row to run.
        warmed: Remaining discard budget per (build key, stage).
        threads: Value for ``@THREADS@``.
        inputs: Values for ``@INPUT:<id>@``.
        fixtures: Values for ``@FIXTURE:<name>@``.
        gpus: Optional container GPU spec.

    Returns:
        The sample to record.
    """
    state = warmed
    while True:
        sample = runner.run_once(
            workspace,
            config,
            tree,
            row,
            threads=threads,
            inputs=inputs,
            fixtures=fixtures,
            gpus=gpus,
        )
        key = (tree.key, sample.stage)
        remaining = state.get(key, config.run.warmup)
        if remaining > 0 and sample.wall <= config.run.warmup_below:
            logger.info(
                "warm-up %s %s: %.3f s <= %.3f s (discarded)",
                tree.variant.label,
                sample.stage,
                sample.wall,
                config.run.warmup_below,
            )
            state[key] = remaining - 1
            continue
        if remaining > 0:
            logger.info(
                "no warm-up for %s %s: %.3f s > %.3f s",
                tree.variant.label,
                sample.stage,
                sample.wall,
                config.run.warmup_below,
            )
        state[key] = 0
        return sample


def serialized_campaign(func: Callable[..., Any]) -> Callable[..., Any]:
    """Run a campaign under the workspace campaign lock."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        config: Config = kwargs.get("config") or args[1]
        with config.workspace.lock("campaign"):
            return func(*args, **kwargs)

    return wrapper


def _fixture_from_any_tree(
    workspace: Workspace,
    config: Config,
    trees: Sequence[build.BuildTree],
    spec: FixtureSpec,
    threads: int,
) -> Path:
    """Build a fixture with the first variant that can build it.

    Fixtures are shared by the whole campaign, but a spec may name inputs
    only one checkout has (a Rust tree has no C factor-base generator),
    so the tree that provides them is the tree that builds it. The first
    failure is reported only if no tree succeeds.

    Args:
        workspace: Project workspace.
        config: Project manifest.
        trees: Built variants, baseline first.
        spec: Fixture to build.
        threads: Thread count for ``@THREADS@``.

    Returns:
        The fixture directory.

    Raises:
        FixtureError: When no variant can build it.
    """
    errors: list[str] = []
    for tree in trees:
        try:
            return ensure_fixture(
                workspace, config, tree, spec, threads=threads
            )
        except FixtureError as exc:
            errors.append(f"{tree.key}: {exc}")
    raise FixtureError(
        f"no variant could build fixture {spec.name!r}:\n" + "\n".join(errors)
    )


@serialized_campaign
def run_campaign(
    store: Store,
    config: Config,
    *,
    variants: list[Variant],
    rows: list[BenchRow],
    rounds: int,
    reps: int,
    threads: int,
    note: str | None = None,
    force: bool = False,
    inputs: Mapping[str, str] | None = None,
    fixtures: Mapping[str, str] | None = None,
    fixture_specs: Sequence[FixtureSpec] | None = None,
    fixture_variant: Variant | None = None,
    gpus: str | None = None,
    implementation: str = "",
    granularity: str = "micro",
    input_set_version: str | None = None,
) -> CampaignResult:
    """Run one interleaved campaign.

    Args:
        store: Benchmark store.
        config: Project manifest.
        variants: Baseline first, then one or more alternatives. Labels
            must be unique.
        rows: Suite rows.
        rounds: Interleaved rounds.
        reps: Repetitions per variant per round.
        threads: Thread count for ``@THREADS@``.
        note: Free-form note stored on every run.
        force: Skip the quiet-host refusal.
        inputs: Values for ``@INPUT:<id>@``.
        fixtures: Pre-resolved values for ``@FIXTURE:<name>@``.
        fixture_variant: Optional extra variant built only to produce
            fixtures. A campaign whose arms cannot build a fixture (a
            test arm in a checkout without the tool that makes it) names
            a variant that can, and the fixture is shared as usual. The
            variant is never measured.
        fixture_specs: Fixture definitions built once per campaign,
            before any row runs, and shared by every variant (the key
            hashes the command and its input contents, so a fixture with
            the same inputs is the same artifact). A spec is built with
            the first variant whose checkout contains its declared
            inputs, because not every variant can build every fixture: a
            Rust checkout has no makefb. Resolved paths take precedence
            over ``fixtures``.
        gpus: Optional container GPU spec.
        implementation: Implementation label recorded on runs.
        granularity: ``micro`` or ``pipeline``.
        input_set_version: Input set version recorded on runs.

    Returns:
        The runs, build keys, and comparisons.

    Raises:
        ValueError: On fewer than two variants or duplicate labels.
        preflight.PreflightError: When the host is not quiet.
        build.BuildError: When a variant cannot be built.
        fixtures.FixtureError: When a fixture cannot be built.
        runner.RunError: When a row fails.
    """
    if len(variants) < 2:
        raise ValueError("a campaign needs a baseline and at least one variant")
    labels = [variant.label for variant in variants]
    if len(set(labels)) != len(labels):
        raise ValueError(f"variant labels must be unique: {labels}")
    preflight.check(config.preflight, force)

    workspace = config.workspace
    workspace.ensure()
    trees = [
        build.ensure_built(workspace, config, variant) for variant in variants
    ]
    shared_fixtures = dict(fixtures or {})
    if fixture_specs:
        builders = list(trees)
        if fixture_variant is not None:
            builders.insert(
                0, build.ensure_built(workspace, config, fixture_variant)
            )
        for spec in fixture_specs:
            directory = _fixture_from_any_tree(
                workspace, config, builders, spec, threads
            )
            shared_fixtures[spec.name] = (
                f"/scratch/fixtures/{directory.name}"
                if config.recipe_for(trees[0].variant).mode == "container"
                else str(directory)
            )
    per_tree_fixtures = {tree.key: dict(shared_fixtures) for tree in trees}

    digest = (
        container.image_digest(config.run.image or "")
        if config.build.mode == "container" and config.run.image
        else ""
    )
    probes = plugins.load_all("velo.probes")
    identity = environment.host_identity()
    hardware = store.hardware_id(
        hostname=str(identity["hostname"]),
        cpu_model=str(identity["cpu_model"]),
        cpu_cores=int(identity["cpu_cores"]),
        ram_bytes=identity["ram_bytes"],
        gpus_json=str(identity["gpus_json"]),
    )
    flags = config.build.flags
    rows_meta = _row_params(rows, config)
    run_ids: list[int] = []
    for variant, tree in zip(variants, trees, strict=True):
        snapshot = environment.machine_state_json(
            probes,
            forced=force,
            config_hash=config.config_hash,
            variant=variant.label,
            build_key=tree.key,
            build_flags=variant.build_flags or flags,
        )
        run_id = store.insert_run(
            project=config.project.name,
            source_commit=tree.sha,
            variant=variant.label,
            implementation=implementation,
            granularity=granularity,
            params_overrides={"rows": rows_meta},
            bench_image_digest=digest,
            build_flags=variant.build_flags or flags,
            config_hash=config.config_hash,
            hardware_id=hardware,
            environment=snapshot,
            input_set_version=input_set_version,
            status="running",
            note=note,
            commit_authored_at=build.commit_time(
                tree.repo or config.repo_for(variant), tree.sha
            ),
        )
        run_ids.append(run_id)
    by_label = {
        variant.label: (index, variant, tree)
        for index, (variant, tree) in enumerate(
            zip(variants, trees, strict=True)
        )
    }
    warmed: dict[tuple[str, str], int] = {}
    schedule = interleave_schedule(rounds, reps, tuple(labels))
    try:
        for label, round_number, repetition in schedule:
            index, variant, tree = by_label[label]
            for row in rows:
                sample = _sampled_run(
                    workspace,
                    config,
                    tree,
                    row,
                    warmed=warmed,
                    threads=threads,
                    inputs=inputs,
                    fixtures=per_tree_fixtures.get(tree.key, fixtures),
                    gpus=gpus,
                )
                store.insert_sample(
                    run_id=run_ids[index],
                    stage=sample.stage,
                    binary=row.binary,
                    value=sample.value,
                    wall_seconds=sample.wall,
                    cpu_seconds=sample.cpu,
                    throughput=sample.throughput,
                    metric=sample.metric,
                    unit=sample.unit,
                    exit_status=sample.exit_code,
                )
                logger.debug(
                    "round %d rep %d %s %s: %.6g %s",
                    round_number,
                    repetition,
                    label,
                    sample.stage,
                    sample.value,
                    sample.unit,
                )
    except Exception:
        for run_id in run_ids:
            store.finish_run(run_id, "failed")
        raise
    for run_id in run_ids:
        store.finish_run(run_id, "finished")

    stage_meta = analyze.stage_meta_from_rows(rows, config)
    baseline = run_ids[0]
    comparisons: dict[str, dict[str, Comparison]] = {}
    for index, variant in enumerate(variants[1:], start=1):
        comparisons[variant.label] = analyze.compare_runs(
            store,
            baseline,
            run_ids[index],
            stage_meta=stage_meta,
            alpha=0.05,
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
