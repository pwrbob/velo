"""Strict parsing of ``velo.toml``.

Unknown keys are rejected: a typo in a manifest must fail loudly instead
of silently changing what gets measured.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from velo.model import Variant
from velo.workspace import MANIFEST_NAME, Workspace, find_project_root

VALID_MODES = ("local", "container")
VALID_KINDS = ("wall", "cpu", "rss", "regex")
VALID_DIRECTIONS = ("lower", "higher")


class ConfigError(ValueError):
    """Raised for an invalid manifest."""


@dataclass(frozen=True)
class MetricConfig:
    """One entry of the ``[metrics]`` table."""

    name: str
    kind: str = "wall"
    regex: str | None = None
    group: int = 1
    unit: str = "s"
    direction: str = "lower"


@dataclass(frozen=True)
class ProjectConfig:
    """The ``[project]`` table."""

    name: str
    source_repo: str = "."
    license: str | None = None


@dataclass(frozen=True)
class BuildConfig:
    """A build recipe: the ``[build]`` table, or one of its recipes.

    A project with more than one toolchain (a C tree built with cmake
    and a Rust tree built with cargo, say) declares the alternatives
    under ``[build.recipes]`` and a variant selects one, so a single
    campaign can compare builds that share nothing but the concept of a
    build tree.

    A recipe may also name the checkout it belongs to (``repo``). A
    variant then needs no recipe argument at all: the checkout it is
    built from picks the toolchain, so ``--repo-b ../rust-tree`` is
    enough and no campaign can silently build a checkout with the wrong
    toolchain.
    """

    mode: str = "local"
    image: str | None = None
    configure_cmd: tuple[str, ...] = ()
    build_cmd: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()
    flags: str = ""
    env: Mapping[str, str] = field(default_factory=dict)
    repo: str | None = None


@dataclass(frozen=True)
class RunConfig:
    """The ``[run]`` table."""

    image: str | None = None
    container_workdir: str = "/scratch/work"
    src_template: str = "/scratch/build/{key}.src"
    build_template: str = "/scratch/build/{key}"
    tokens: Mapping[str, str] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=dict)
    docker_args: tuple[str, ...] = ()
    extra_volumes: tuple[str, ...] = ()
    warmup: int = 0
    warmup_below: float = 1.0


@dataclass(frozen=True)
class PhasesConfig:
    """The ``[phases]`` table."""

    order: tuple[str, ...] = ()
    extractor: str | None = None


@dataclass(frozen=True)
class PipelineConfig:
    """The ``[pipeline]`` table."""

    command: tuple[str, ...] = ()
    workdir: str | None = None
    inputs: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PolicyConfig:
    """The ``[policy]`` table.

    ``stage_of_record`` maps a phase to the stage (or stages) a candidate
    in that phase may be recorded on. A phase with several acceptable
    stages, such as a sieving phase measured on either a whole-host row
    or a CPU-only row, lists them all.
    """

    regimes: tuple[str, ...] = ("small", "large")
    stage_of_record: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    require_large_regime: bool = True
    mde_micro: float = 0.01
    mde_pipeline: float = 0.05
    logbook: Mapping[str, str] = field(
        default_factory=lambda: {
            "accept": "IMPROVEMENTS.md",
            "reject": "NEGATIVE.md",
            "unresolved": "UNRESOLVED.md",
        }
    )


@dataclass(frozen=True)
class PreflightConfig:
    """The ``[preflight]`` table."""

    require_quiet: bool = True
    forbidden_containers: tuple[str, ...] = ()
    max_cpu_percent: float = 10.0
    cpu_sample_seconds: float = 0.5


BUILTIN_METRICS: dict[str, MetricConfig] = {
    "wall": MetricConfig(name="wall", kind="wall", unit="s"),
    "cpu": MetricConfig(name="cpu", kind="cpu", unit="s"),
}


@dataclass(frozen=True)
class Config:
    """A fully validated project manifest."""

    workspace: Workspace
    project: ProjectConfig
    state_dir: str
    build: BuildConfig
    recipes: Mapping[str, BuildConfig]
    run: RunConfig
    metrics: Mapping[str, MetricConfig]
    phases: PhasesConfig
    pipeline: PipelineConfig
    policy: PolicyConfig
    preflight: PreflightConfig

    @property
    def source_repo(self) -> Path:
        """Absolute path of the source git checkout."""
        return (self.workspace.root / self.project.source_repo).resolve()

    @property
    def config_hash(self) -> str:
        """Stable hash of the manifest bytes."""
        data = self.workspace.manifest_path.read_bytes()
        return hashlib.sha256(data).hexdigest()[:16]

    @property
    def build_config_hash(self) -> str:
        """Hash of the manifest fields that shape a build tree.

        Only build-affecting fields are hashed, so editing an unrelated
        section (policy thresholds, preflight limits) keeps existing
        build trees valid and does not force a rebuild.
        """
        payload = {
            "recipe": _recipe_payload(self.build),
            "run_image": self.run.image,
            "src_template": self.run.src_template,
            "build_template": self.run.build_template,
            "docker_args": list(self.run.docker_args),
            "extra_volumes": list(self.run.extra_volumes),
        }
        text = json.dumps(payload, sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    def recipe_hash(self, variant: Variant | None = None) -> str:
        """Hash of the build recipe a variant uses.

        Only the recipe in play is hashed, so editing (or adding) another
        toolchain's recipe keeps existing build trees valid.
        """
        payload = json.dumps(
            _recipe_payload(self.recipe_for(variant)), sort_keys=True
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def recipe_for(self, variant: Variant | None = None) -> BuildConfig:
        """The build recipe a variant uses.

        Resolution order: the recipe the variant names, then the recipe
        that owns the variant's checkout (``repo`` in the recipe), then
        ``[build]``.

        Args:
            variant: Variant naming a recipe or a checkout; None means
                ``[build]``.

        Returns:
            The recipe.

        Raises:
            ConfigError: When the variant names an unknown recipe.
        """
        name = variant.recipe if variant else None
        if name:
            try:
                return self.recipes[name]
            except KeyError:
                raise ConfigError(
                    f"variant {variant.label if variant else ''} names"
                    f" unknown build recipe {name!r};"
                    f" defined: {sorted(self.recipes)}"
                ) from None
        if variant is not None:
            checkout = self.repo_for(variant)
            for recipe in self.recipes.values():
                if recipe.repo and self._resolve(recipe.repo) == checkout:
                    return recipe
        return self.build

    def _resolve(self, relative: str) -> Path:
        """Resolve a manifest-relative path against the project root."""
        return (self.workspace.root / relative).resolve()

    def repo_for(self, variant: Variant | None = None) -> Path:
        """Absolute source checkout for a variant.

        Args:
            variant: Variant whose ``source_repo`` overrides the project
                default; None means the project default.

        Returns:
            The resolved repository path.
        """
        relative = (
            variant.source_repo
            if variant is not None and variant.source_repo
            else self.project.source_repo
        )
        return (self.workspace.root / relative).resolve()

    def metric(self, name: str) -> MetricConfig:
        """Return a metric definition, falling back to the built-ins."""
        if name in self.metrics:
            return self.metrics[name]
        if name in BUILTIN_METRICS:
            return BUILTIN_METRICS[name]
        raise ConfigError(
            f"unknown metric {name!r}; define it under [metrics] or use"
            f" one of {sorted(BUILTIN_METRICS)}"
        )

    @classmethod
    def load(
        cls,
        root: Path | str | None = None,
        state: str | None = None,
    ) -> Config:
        """Load and validate a manifest.

        Args:
            root: Project root; discovered from the current directory
                when omitted.
            state: Optional state directory override.

        Returns:
            The parsed configuration.

        Raises:
            ConfigError: On any schema or value problem.
            WorkspaceError: When the workspace violates self-containment.
        """
        project_root = (
            Path(root).resolve() if root is not None else find_project_root()
        )
        path = project_root / MANIFEST_NAME
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        state_raw = data.get("state", {})
        if not isinstance(state_raw, dict):
            raise ConfigError("[state] must be a table")
        configured_state = state_raw.get("dir")
        if configured_state is not None and not isinstance(
            configured_state, str
        ):
            raise ConfigError("[state].dir must be a string")
        ws = Workspace.load(project_root, state or configured_state)
        return parse_config(data, ws)

    def as_dict(self) -> dict[str, Any]:
        """Render the parsed configuration as plain data (for hashing)."""
        return {
            "project": self.project.name,
            "state_dir": self.state_dir,
            "build": {
                "mode": self.build.mode,
                "image": self.build.image,
                "configure_cmd": list(self.build.configure_cmd),
                "build_cmd": list(self.build.build_cmd),
                "targets": list(self.build.targets),
                "flags": self.build.flags,
                "env": dict(self.build.env),
            },
            "run": {
                "image": self.run.image,
                "container_workdir": self.run.container_workdir,
                "src_template": self.run.src_template,
                "build_template": self.run.build_template,
                "tokens": dict(self.run.tokens),
                "env": dict(self.run.env),
                "docker_args": list(self.run.docker_args),
                "extra_volumes": list(self.run.extra_volumes),
                "warmup": self.run.warmup,
                "warmup_below": self.run.warmup_below,
            },
        }


def _unknown(section: str, data: Mapping[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(data) - allowed)
    if extra:
        raise ConfigError(f"[{section}] has unknown keys: {', '.join(extra)}")


def _table(data: Mapping[str, Any], key: str, section: str) -> dict[str, Any]:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"[{section}] must be a table")
    return value


def _as_str(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{where} must be a non-empty string")
    return value


def _as_opt_str(value: Any, where: str) -> str | None:
    if value is None:
        return None
    return _as_str(value, where)


RECIPE_KEYS = (
    "mode",
    "image",
    "configure_cmd",
    "build_cmd",
    "targets",
    "flags",
    "env",
    "repo",
)


def _build_recipes(value: Any, default: BuildConfig) -> dict[str, BuildConfig]:
    """Parse ``[build.recipes.<name>]`` as overrides of ``[build]``.

    A recipe names the toolchain a variant is built with. Every field is
    optional and inherits ``[build]``, so a Rust recipe in a cmake
    project only states what differs.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError("[build.recipes] must be a table")
    recipes: dict[str, BuildConfig] = {}
    for name, raw in value.items():
        if not isinstance(name, str) or not name:
            raise ConfigError("[build.recipes] keys must be strings")
        where = f"[build.recipes.{name}]"
        if not isinstance(raw, dict):
            raise ConfigError(f"{where} must be a table")
        _unknown(where, raw, set(RECIPE_KEYS))
        recipe = BuildConfig(
            mode=_as_opt_str(raw.get("mode"), f"{where}.mode") or default.mode,
            image=(
                _as_opt_str(raw.get("image"), f"{where}.image")
                if "image" in raw
                else default.image
            ),
            configure_cmd=(
                _as_cmd(raw.get("configure_cmd"), f"{where}.configure_cmd")
                if "configure_cmd" in raw
                else default.configure_cmd
            ),
            build_cmd=(
                _as_cmd(raw.get("build_cmd"), f"{where}.build_cmd")
                if "build_cmd" in raw
                else default.build_cmd
            ),
            targets=(
                _as_str_list(raw.get("targets"), f"{where}.targets")
                if "targets" in raw
                else default.targets
            ),
            flags=(
                (_as_opt_str(raw.get("flags"), f"{where}.flags") or "")
                if "flags" in raw
                else default.flags
            ),
            env=(
                _env_table(raw.get("env"), f"{where}.env")
                if "env" in raw
                else default.env
            ),
            repo=_as_opt_str(raw.get("repo"), f"{where}.repo"),
        )
        if recipe.mode == "container" and not recipe.image:
            raise ConfigError(f"{where}.image is required in container mode")
        if not recipe.build_cmd and not recipe.configure_cmd:
            raise ConfigError(f"{where} defines no configure_cmd or build_cmd")
        recipes[name] = recipe
    return recipes


def _recipe_payload(recipe: BuildConfig) -> dict[str, Any]:
    """The build-affecting fields of one recipe, for the build key."""
    return {
        "mode": recipe.mode,
        "image": recipe.image,
        "configure_cmd": list(recipe.configure_cmd),
        "build_cmd": list(recipe.build_cmd),
        "targets": list(recipe.targets),
        "flags": recipe.flags,
        "env": dict(sorted(recipe.env.items())),
        "repo": recipe.repo,
    }


def _as_cmd(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
        isinstance(v, str) for v in value
    ):
        raise ConfigError(f"{where} must be a list of strings")
    return tuple(value)


def _as_str_list(value: Any, where: str) -> tuple[str, ...]:
    return _as_cmd(value, where)


def _env_table(value: Any, where: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise ConfigError(f"{where} must be a table of strings")
    return {str(k): str(v) for k, v in value.items()}


def _as_float(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where} must be a number")
    return float(value)


def parse_config(data: Mapping[str, Any], workspace: Workspace) -> Config:
    """Validate a decoded manifest.

    Args:
        data: Decoded TOML mapping.
        workspace: The workspace the manifest belongs to.

    Returns:
        The configuration.

    Raises:
        ConfigError: On any schema or value problem.
    """
    _unknown(
        "velo.toml",
        data,
        {
            "project",
            "state",
            "build",
            "run",
            "metrics",
            "phases",
            "pipeline",
            "policy",
            "preflight",
        },
    )

    project_raw = _table(data, "project", "project")
    _unknown("project", project_raw, {"name", "source_repo", "license"})
    project = ProjectConfig(
        name=_as_str(project_raw.get("name"), "[project].name"),
        source_repo=_as_opt_str(project_raw.get("source_repo"), "source_repo")
        or ".",
        license=_as_opt_str(project_raw.get("license"), "license"),
    )

    state_raw = _table(data, "state", "state")
    _unknown("state", state_raw, {"dir"})
    state_dir = (
        _as_opt_str(state_raw.get("dir"), "[state].dir")
        or workspace.state_dir.name
    )

    build_raw = _table(data, "build", "build")
    _unknown(
        "build",
        build_raw,
        {
            "mode",
            "image",
            "configure_cmd",
            "build_cmd",
            "targets",
            "flags",
            "env",
            "repo",
            "recipes",
        },
    )
    build = BuildConfig(
        mode=_as_opt_str(build_raw.get("mode"), "[build].mode") or "local",
        image=_as_opt_str(build_raw.get("image"), "[build].image"),
        configure_cmd=_as_cmd(build_raw.get("configure_cmd"), "configure_cmd"),
        build_cmd=_as_cmd(build_raw.get("build_cmd"), "build_cmd"),
        targets=_as_str_list(build_raw.get("targets"), "targets"),
        flags=_as_opt_str(build_raw.get("flags"), "flags") or "",
        env=_env_table(build_raw.get("env"), "[build].env"),
        repo=_as_opt_str(build_raw.get("repo"), "[build].repo"),
    )
    if build.mode == "container" and not build.image:
        raise ConfigError("[build].image is required in container mode")
    recipes = _build_recipes(build_raw.get("recipes"), build)

    run_raw = _table(data, "run", "run")
    _unknown(
        "run",
        run_raw,
        {
            "image",
            "container_workdir",
            "src_template",
            "build_template",
            "tokens",
            "env",
            "docker_args",
            "extra_volumes",
            "warmup",
            "warmup_below",
        },
    )
    tokens_raw = run_raw.get("tokens", {})
    if not isinstance(tokens_raw, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in tokens_raw.items()
    ):
        raise ConfigError("[run].tokens must be a table of strings")
    run = RunConfig(
        image=_as_opt_str(run_raw.get("image"), "[run].image") or build.image,
        container_workdir=_as_opt_str(
            run_raw.get("container_workdir"), "container_workdir"
        )
        or "/scratch/work",
        src_template=_as_opt_str(run_raw.get("src_template"), "src_template")
        or "/scratch/build/{key}.src",
        build_template=_as_opt_str(
            run_raw.get("build_template"), "build_template"
        )
        or "/scratch/build/{key}",
        tokens={str(k): str(v) for k, v in tokens_raw.items()},
        env=_env_table(run_raw.get("env"), "[run].env"),
        docker_args=_as_str_list(
            run_raw.get("docker_args"), "[run].docker_args"
        ),
        extra_volumes=_as_str_list(
            run_raw.get("extra_volumes"), "[run].extra_volumes"
        ),
    )
    warmup = int(_as_float(run_raw.get("warmup", 0), "[run].warmup"))
    if warmup < 0:
        raise ConfigError("[run].warmup must be >= 0")
    warmup_below = _as_float(
        run_raw.get("warmup_below", 1.0), "[run].warmup_below"
    )
    if warmup_below <= 0:
        raise ConfigError("[run].warmup_below must be > 0 seconds")
    run = dataclasses.replace(run, warmup=warmup, warmup_below=warmup_below)
    for volume in run.extra_volumes:
        host, sep, _container = volume.partition(":")
        if not sep or not host:
            raise ConfigError(
                f"[run].extra_volumes entry {volume!r} must be HOST:CONTAINER"
            )

    metrics_raw = _table(data, "metrics", "metrics")
    metrics = dict(BUILTIN_METRICS)
    for name, raw in metrics_raw.items():
        if not isinstance(raw, dict):
            raise ConfigError(f"[metrics.{name}] must be a table")
        _unknown(
            f"metrics.{name}",
            raw,
            {"kind", "regex", "group", "unit", "direction"},
        )
        metric = MetricConfig(
            name=name,
            kind=_as_opt_str(raw.get("kind"), f"[metrics.{name}].kind")
            or "wall",
            regex=_as_opt_str(raw.get("regex"), f"[metrics.{name}].regex"),
            group=int(
                _as_float(raw.get("group", 1), f"[metrics.{name}].group")
            ),
            unit=_as_opt_str(raw.get("unit"), f"[metrics.{name}].unit") or "s",
            direction=_as_opt_str(
                raw.get("direction"), f"[metrics.{name}].direction"
            )
            or "lower",
        )
        if not metric.kind:
            raise ConfigError(f"[metrics.{name}].kind must not be empty")
        if metric.kind == "regex" and not metric.regex:
            raise ConfigError(
                f"[metrics.{name}].regex is required for kind='regex'"
            )
        if metric.direction not in VALID_DIRECTIONS:
            raise ConfigError(
                f"[metrics.{name}].direction must be one of {VALID_DIRECTIONS}"
            )
        metrics[name] = metric

    phases_raw = _table(data, "phases", "phases")
    _unknown("phases", phases_raw, {"order", "extractor"})
    phases = PhasesConfig(
        order=_as_str_list(phases_raw.get("order"), "order"),
        extractor=_as_opt_str(phases_raw.get("extractor"), "extractor"),
    )

    pipeline_raw = _table(data, "pipeline", "pipeline")
    _unknown("pipeline", pipeline_raw, {"command", "workdir", "inputs"})
    pipeline = PipelineConfig(
        command=_as_cmd(pipeline_raw.get("command"), "pipeline.command"),
        workdir=_as_opt_str(pipeline_raw.get("workdir"), "pipeline.workdir"),
        inputs=_env_table(pipeline_raw.get("inputs"), "[pipeline].inputs"),
    )

    policy_raw = _table(data, "policy", "policy")
    _unknown(
        "policy",
        policy_raw,
        {
            "regimes",
            "stage_of_record",
            "require_large_regime",
            "mde_micro",
            "mde_pipeline",
            "logbook",
        },
    )
    regimes = _as_str_list(policy_raw.get("regimes"), "regimes") or (
        "small",
        "large",
    )
    if not set(regimes) <= {"small", "large"} or not regimes:
        raise ConfigError(
            "[policy].regimes must be a non-empty subset of ['small', 'large']"
        )
    stage_raw = policy_raw.get("stage_of_record", {})
    if not isinstance(stage_raw, dict):
        raise ConfigError("[policy].stage_of_record must be a table")
    stage_of_record: dict[str, tuple[str, ...]] = {}
    for phase, value in stage_raw.items():
        if not isinstance(phase, str):
            raise ConfigError("[policy].stage_of_record keys must be strings")
        if isinstance(value, str):
            stage_of_record[phase] = (value,)
        elif (
            isinstance(value, list)
            and value
            and all(isinstance(v, str) for v in value)
        ):
            stage_of_record[phase] = tuple(value)
        else:
            raise ConfigError(
                f"[policy].stage_of_record[{phase!r}] must be a stage name"
                " or a non-empty list of stage names"
            )
    logbook_raw = policy_raw.get("logbook", {})
    if not isinstance(logbook_raw, dict) or not all(
        isinstance(k, str) and isinstance(v, str)
        for k, v in logbook_raw.items()
    ):
        raise ConfigError("[policy].logbook must be a table of strings")
    default_logbook = {
        "accept": "IMPROVEMENTS.md",
        "reject": "NEGATIVE.md",
        "unresolved": "UNRESOLVED.md",
    }
    default_logbook.update({str(k): str(v) for k, v in logbook_raw.items()})
    policy = PolicyConfig(
        regimes=tuple(regimes),
        stage_of_record=stage_of_record,
        require_large_regime=bool(policy_raw.get("require_large_regime", True)),
        mde_micro=_as_float(policy_raw.get("mde_micro", 0.01), "mde_micro"),
        mde_pipeline=_as_float(
            policy_raw.get("mde_pipeline", 0.05), "mde_pipeline"
        ),
        logbook=default_logbook,
    )
    if not (0.0 < policy.mde_micro < 1.0 and 0.0 < policy.mde_pipeline < 1.0):
        raise ConfigError("MDE targets must be in (0, 1)")

    preflight_raw = _table(data, "preflight", "preflight")
    _unknown(
        "preflight",
        preflight_raw,
        {
            "require_quiet",
            "forbidden_containers",
            "max_cpu_percent",
            "cpu_sample_seconds",
        },
    )
    max_cpu = _as_float(
        preflight_raw.get("max_cpu_percent", 10.0), "max_cpu_percent"
    )
    sample_seconds = _as_float(
        preflight_raw.get("cpu_sample_seconds", 0.5), "cpu_sample_seconds"
    )
    if not 0.0 <= max_cpu <= 100.0:
        raise ConfigError("[preflight].max_cpu_percent must be in [0, 100]")
    if sample_seconds <= 0.0 or sample_seconds > 30.0:
        raise ConfigError("[preflight].cpu_sample_seconds must be in (0, 30]")
    preflight = PreflightConfig(
        require_quiet=bool(preflight_raw.get("require_quiet", True)),
        forbidden_containers=_as_str_list(
            preflight_raw.get("forbidden_containers"), "forbidden_containers"
        ),
        max_cpu_percent=max_cpu,
        cpu_sample_seconds=sample_seconds,
    )

    return Config(
        workspace=workspace,
        project=project,
        state_dir=state_dir,
        build=build,
        recipes=recipes,
        run=run,
        metrics=metrics,
        phases=phases,
        pipeline=pipeline,
        policy=policy,
        preflight=preflight,
    )
