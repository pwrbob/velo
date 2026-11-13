"""Tests for the per-variant repo, container flags, fixture wiring,
multi-stage policy, summary view, decision uniqueness and logbook
decision lines."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

import pytest

from conftest import make_project
from velo import (
    build,
    container,
    fixtures,
    logbook,
    metrics,
    pipeline,
)
from velo import campaign as campaign_mod
from velo import project as project_mod
from velo import runner as runner_mod
from velo.analyze import compare_runs
from velo.build import build_key
from velo.campaign import run_campaign
from velo.config import Config, ConfigError
from velo.fixtures import FixtureSpec
from velo.logbook import append_entry
from velo.model import BenchRow, Variant
from velo.policy import stage_of_record
from velo.store import Store, comparison_from_row
from velo.suite import load_suite


def _commit(repo: Path, message: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "add", "."], check=True, capture_output=True
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.email=dev@example.com",
            "-c",
            "user.name=dev",
            "commit",
            "-q",
            "-m",
            message,
        ],
        check=True,
        capture_output=True,
    )


def test_build_key_ignores_unrelated_manifest_edits(project: Path) -> None:
    """Editing policy must not invalidate existing build trees."""
    before = Config.load(project).build_config_hash
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "require_large_regime = true", "require_large_regime = false"
        ),
        encoding="utf-8",
    )
    after = Config.load(project).build_config_hash
    assert before == after


def test_build_key_changes_with_build_command(project: Path) -> None:
    before = Config.load(project).build_config_hash
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            '"-O2", "-o"', '"-O3", "-o"'
        ),
        encoding="utf-8",
    )
    assert Config.load(project).build_config_hash != before


def test_build_key_ignores_warmup_settings(project: Path) -> None:
    """How often a run is repeated must not invalidate the build tree."""
    before = Config.load(project).build_config_hash
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[run]\n", "[run]\nwarmup = 3\n"
        ),
        encoding="utf-8",
    )
    assert Config.load(project).build_config_hash == before


def test_build_key_differs_per_repo() -> None:
    one = build_key("abc", repo="/a")
    two = build_key("abc", repo="/b")
    assert one != two


def test_variant_with_its_own_repo_builds_from_it(project: Path) -> None:
    """A variant may resolve its ref in a different checkout."""
    other = make_project(project.parent / "other")
    config = Config.load(project)
    assert config.repo_for(Variant(ref="HEAD", label="baseline")) == (
        project.resolve()
    )
    assert (
        config.repo_for(
            Variant(ref="HEAD", label="variant", source_repo="../other")
        )
        == other.resolve()
    )


def test_stage_of_record_accepts_several_stages(project: Path) -> None:
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'stage_of_record = { compute = "large" }',
            'stage_of_record = { compute = ["large", "large_cpu"] }',
        ),
        encoding="utf-8",
    )
    policy = Config.load(project).policy
    assert stage_of_record(policy, "compute", "large") == "large"
    assert stage_of_record(policy, "compute", "large_cpu") == "large_cpu"
    with pytest.raises(ValueError, match="requires stage of record"):
        stage_of_record(policy, "compute", "small")


def test_stage_of_record_rejects_empty_list(project: Path) -> None:
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'stage_of_record = { compute = "large" }',
            "stage_of_record = { compute = [] }",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="non-empty list"):
        Config.load(project)


def test_extra_volumes_validation(project: Path) -> None:
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8").replace(
        "[run]\n", '[run]\nextra_volumes = ["oops"]\n'
    )
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="HOST:CONTAINER"):
        Config.load(project)


def test_extra_volumes_resolve_relative_to_root(project: Path) -> None:
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8").replace(
        "[run]\n",
        '[run]\nextra_volumes = ["data:/data"]\n'
        'docker_args = ["--shm-size=1g"]\n',
    )
    manifest.write_text(text, encoding="utf-8")
    config = Config.load(project)
    assert config.run.extra_volumes == ("data:/data",)
    assert config.run.docker_args == ("--shm-size=1g",)


def test_container_run_passes_docker_args_and_volumes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config.load(project)
    config.workspace.ensure()
    captured: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(argv: list[str], **kwargs: object) -> Done:
        captured.append(argv)
        return Done()

    monkeypatch.setattr(container.subprocess, "run", fake_run)
    container.run(
        "img:1",
        "true",
        workspace=config.workspace,
        workdir="/scratch/work",
        docker_args=("--runtime=nvidia",),
        extra_volumes=("data:/data",),
        scratch="run-abc",
    )
    argv = captured[0]
    assert "--runtime=nvidia" in argv
    assert argv[argv.index("--runtime=nvidia") + 1] == "img:1"
    assert f"{project.resolve() / 'data'}:/data" in argv
    assert "TMPDIR=/scratch/tmp/run-abc" in argv
    assert (config.workspace.tmp_dir / "tmp" / "run-abc").is_dir()


def test_fixtures_built_once_and_injected(project: Path) -> None:
    """A campaign builds its fixtures and expands @FIXTURE:name@."""
    spec = fixtures.FixtureSpec(
        name="fb",
        command=(
            "sh",
            "-c",
            "printf 'x' > @OUT@/fb.txt",
        ),
    )
    rows = [
        BenchRow(
            name="stage",
            binary="bench",
            args=("--workload", "1000"),
        )
    ]
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        result = run_campaign(
            store,
            config,
            variants=[
                Variant(ref="HEAD", label="baseline"),
                Variant(ref="HEAD", label="variant"),
            ],
            rows=rows,
            rounds=1,
            reps=1,
            threads=1,
            fixture_specs=[spec],
        )
    finally:
        store.close()
    assert result.runs
    built = list(config.workspace.fixtures_dir.iterdir())
    assert built, "fixture directory not created"
    assert (built[0] / "fb.txt").is_file()


def test_summary_view_works_on_sqlite(project: Path) -> None:
    """stddev_samp is not built in; the store registers it."""
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        hardware = store.hardware_id("host", "cpu", 8)
        run = store.insert_run(
            project="demo",
            source_commit="sha",
            variant="baseline",
            hardware_id=hardware,
        )
        for value in (1.0, 2.0, 3.0):
            store.insert_sample(
                run_id=run, stage="s", binary="bench", value=value
            )
        row = store.conn.execute(
            "SELECT stddev_value FROM v_benchmark_summary"
        ).fetchone()
    finally:
        store.close()
    assert row is not None
    assert row["stddev_value"] == pytest.approx(1.0)


def test_second_decision_is_refused(project: Path) -> None:
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        hardware = store.hardware_id("host", "cpu", 8)
        run_a = store.insert_run(
            project="demo",
            source_commit="a",
            variant="baseline",
            hardware_id=hardware,
        )
        run_b = store.insert_run(
            project="demo",
            source_commit="b",
            variant="variant",
            hardware_id=hardware,
        )
        for value in (2.0, 2.1, 2.05):
            store.insert_sample(
                run_id=run_a, stage="s", binary="bench", value=value
            )
        for value in (1.0, 1.1, 1.05):
            store.insert_sample(
                run_id=run_b, stage="s", binary="bench", value=value
            )
        compare_runs(store, run_a, run_b)
        row = store.fetch_comparison(run_a, run_b, "s")
        assert row is not None
        store.insert_decision(
            comparison_id=int(row["id"]),
            decision="accept",
            reachability_note="",
            logbook_file="IMPROVEMENTS.md",
        )
        with pytest.raises(ValueError, match="already decided"):
            store.insert_decision(
                comparison_id=int(row["id"]),
                decision="accept",
                reachability_note="",
                logbook_file="IMPROVEMENTS.md",
            )
        assert store.fetch_decision(int(row["id"])) is not None
    finally:
        store.close()


def test_logbook_entry_states_the_decision(tmp_path: Path) -> None:
    path = tmp_path / "NEGATIVE.md"
    comparison = comparison_from_row(
        {
            "n_a": 3,
            "n_b": 3,
            "mean_a": 1.0,
            "mean_b": 1.0,
            "stddev_a": 0.1,
            "stddev_b": 0.1,
            "speedup": 1.0,
            "p_value": 0.9,
            "cohens_d": 0.0,
            "alpha": 0.05,
            "verdict": "no_diff",
            "mde_rel": 0.01,
            "powered": 1,
        }
    )
    append_entry(
        path,
        "no help",
        "aaa",
        "bbb",
        "stage",
        comparison,
        "policy: powered no_diff",
        decision="reject",
    )
    text = path.read_text(encoding="utf-8")
    assert "decision: reject" in text
    assert "verdict: no_diff" in text


def test_suite_still_parses(project: Path) -> None:
    config = Config.load(project)
    rows = load_suite(
        project / "suite.rc",
        metrics=config.metrics,
        regimes=config.policy.regimes,
    )
    assert [row.name for row in rows] == ["small", "large"]


def test_sqlite_connection_reports_no_missing_function(project: Path) -> None:
    """The un-instrumented connection fails, which is why the store
    registers the aggregate itself."""
    plain = sqlite3.connect(":memory:")
    with pytest.raises(sqlite3.OperationalError):
        plain.execute("SELECT stddev_samp(1)").fetchone()


def test_extractor_receives_only_declared_context(tmp_path: Path) -> None:
    seen: dict[str, object] = {}

    def narrow(*, workdir: Path, input_id: str | None = None) -> dict:
        seen["workdir"] = workdir
        seen["input_id"] = input_id
        return {"phase": 1.5}

    raw = pipeline._call_extractor(
        narrow,
        workdir=tmp_path,
        stdout="",
        stderr="",
        input_id="c120",
        run_dir=tmp_path,
    )
    assert raw == {"phase": 1.5}
    assert seen == {"workdir": tmp_path, "input_id": "c120"}


def test_extractor_with_unknown_argument_is_an_error(tmp_path: Path) -> None:
    def wrong(*, nothing: str) -> dict:
        return {}

    with pytest.raises(pipeline.PipelineError, match="unsupported argument"):
        pipeline._call_extractor(wrong, workdir=tmp_path)


def test_phase_mapping_carries_throughput() -> None:
    phases = pipeline._normalise_phases(
        {"sieving": {"seconds": 2.0, "throughput": 12.5, "metric": "cpu"}}
    )
    phase = phases["sieving"]
    assert phase.value == 2.0
    assert phase.cpu_seconds == 2.0
    assert phase.throughput == 12.5
    assert phase.metric == "cpu"


def test_recording_twice_leaves_the_logbook_untouched(project: Path) -> None:
    """The decision guard must run before the logbook is appended."""
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        hardware = store.hardware_id("host", "cpu", 8)
        run_a = store.insert_run(
            project="demo",
            source_commit="a",
            variant="baseline",
            hardware_id=hardware,
            params_overrides={"rows": {"s": {"regime": "large"}}},
        )
        run_b = store.insert_run(
            project="demo",
            source_commit="b",
            variant="variant",
            hardware_id=hardware,
        )
        for value in (2.0, 2.1, 2.05):
            store.insert_sample(
                run_id=run_a, stage="s", binary="bench", value=value
            )
        for value in (1.0, 1.1, 1.05):
            store.insert_sample(
                run_id=run_b, stage="s", binary="bench", value=value
            )
        compare_runs(store, run_a, run_b)
        first = logbook.record_verdict(
            store,
            config,
            run_a=run_a,
            run_b=run_b,
            stage="s",
            title="first",
            note="accepted",
            reachability="test",
        )
        before = first.read_text(encoding="utf-8")
        with pytest.raises(ValueError, match="already decided"):
            logbook.record_verdict(
                store,
                config,
                run_a=run_a,
                run_b=run_b,
                stage="s",
                title="second",
                note="must not appear",
                reachability="test",
            )
        assert first.read_text(encoding="utf-8") == before
        assert "must not appear" not in before
    finally:
        store.close()


def test_failed_samples_are_not_measurements(project: Path) -> None:
    """A sample whose process exited non-zero must not be analysed."""
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        hardware = store.hardware_id("host", "cpu", 8)
        run = store.insert_run(
            project="demo",
            source_commit="a",
            variant="baseline",
            hardware_id=hardware,
        )
        store.insert_sample(
            run_id=run, stage="s", binary="bench", value=1.0, exit_status=0
        )
        store.insert_sample(
            run_id=run, stage="s", binary="bench", value=99.0, exit_status=1
        )
        assert store.fetch_samples(run, "s") == [1.0]
        assert store.fetch_samples_grouped(run, "s") == {None: [1.0]}
    finally:
        store.close()


def test_dry_run_comparison_does_not_write(project: Path) -> None:
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        hardware = store.hardware_id("host", "cpu", 8)
        run_a = store.insert_run(
            project="demo",
            source_commit="a",
            variant="baseline",
            hardware_id=hardware,
        )
        run_b = store.insert_run(
            project="demo",
            source_commit="b",
            variant="variant",
            hardware_id=hardware,
        )
        for value in (2.0, 2.1, 2.05):
            store.insert_sample(
                run_id=run_a, stage="s", binary="bench", value=value
            )
        for value in (1.0, 1.1, 1.05):
            store.insert_sample(
                run_id=run_b, stage="s", binary="bench", value=value
            )
        dry = compare_runs(store, run_a, run_b, persist=False)
        assert dry["s"].verdict is not None
        assert store.fetch_comparison(run_a, run_b, "s") is None
        compare_runs(store, run_a, run_b)
        assert store.fetch_comparison(run_a, run_b, "s") is not None
    finally:
        store.close()


def test_container_creates_the_scratch_directories(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TMPDIR and HOME must exist inside the scratch mount."""
    config = Config.load(project)
    config.workspace.ensure()

    class Done:
        returncode = 0
        stdout = ""
        stderr = ""

    monkeypatch.setattr(container.subprocess, "run", lambda *a, **k: Done())
    container.run(
        "img:1", "true", workspace=config.workspace, workdir="/scratch"
    )
    assert (config.workspace.tmp_dir / "tmp").is_dir()
    assert (config.workspace.tmp_dir / "home").is_dir()
    container.run(
        "img:1",
        "true",
        workspace=config.workspace,
        workdir="/scratch",
        scratch="run-xyz",
    )
    assert (config.workspace.tmp_dir / "tmp" / "run-xyz").is_dir()
    assert (config.workspace.tmp_dir / "home" / "run-xyz").is_dir()


def test_targets_token_reaches_the_build_command(project: Path) -> None:
    """@TARGETS@ is the manifest target list, space-joined."""
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'build_cmd = ["cc", "-O2", "-o", "@BUILD@/bench", "@SRC@/bench.c"]',
            'targets = ["-DWORKLOAD=1"]\n'
            'build_cmd = ["cc", "-O2", "@TARGETS@", "-o", "@BUILD@/bench",'
            ' "@SRC@/bench.c"]',
        ),
        encoding="utf-8",
    )
    config = Config.load(project)
    assert config.build.targets == ("-DWORKLOAD=1",)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    assert tree.binary("bench").is_file()


def test_metric_kind_may_be_a_project_function(project: Path) -> None:
    """A metric can point at a parser in the project tree."""
    (project / "parsers.py").write_text(
        "def half(*, stdout, stderr, wall):\n    return (wall / 2.0, 's')\n",
        encoding="utf-8",
    )
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'fast = { kind = "regex",'
            ' regex = "checksum=([0-9]+)", unit = "ops" }',
            'half = { kind = "parsers:half" }',
        ),
        encoding="utf-8",
    )
    _commit(project, "add a project metric parser")
    config = Config.load(project)
    measured = metrics.measure(
        config.metric("half"),
        stdout="",
        stderr="",
        wall=2.0,
        cpu=None,
        config=config,
    )
    assert measured.value == 1.0
    assert measured.unit == "s"


def test_targets_token_splices_into_separate_arguments() -> None:
    """@TARGETS@ is one argument per target, not a joined string."""
    argv = build.expand_command(
        ("cmake", "--build", "@BUILD@", "--target", "@TARGETS@", "-j", "8"),
        {"threads": 8, "src": "/s", "build": "/b", "extra": {}, "env": {}},
        ("las", "test_trialdiv"),
    )
    assert argv == [
        "cmake",
        "--build",
        "/b",
        "--target",
        "las",
        "test_trialdiv",
        "-j",
        "8",
    ]


def test_build_key_changes_with_the_target_list(project: Path) -> None:
    """Changing what gets built must invalidate the tree."""
    before = Config.load(project).build_config_hash
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[build]\n", '[build]\ntargets = ["bench"]\n'
        ),
        encoding="utf-8",
    )
    assert Config.load(project).build_config_hash != before


def test_warmup_runs_are_discarded(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Warm-up executions happen but never become samples."""
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[run]\n", "[run]\nwarmup = 2\n"
        ),
        encoding="utf-8",
    )
    _commit(project, "add a warm-up")
    config = Config.load(project)
    assert config.run.warmup == 2

    seen: list[float] = []
    real = runner_mod.run_once

    def counting(*args: object, **kwargs: object) -> object:
        sample = real(*args, **kwargs)  # type: ignore[arg-type]
        seen.append(float(sample.value))
        return sample

    monkeypatch.setattr(runner_mod, "run_once", counting)
    store = Store(config.workspace.db_path)
    try:
        rows = load_suite(
            project / "suite.rc",
            metrics=config.metrics,
            regimes=config.policy.regimes,
        )
        result = run_campaign(
            store,
            config,
            variants=[
                Variant(ref="HEAD", label="baseline"),
                Variant(ref="HEAD", label="variant"),
            ],
            rows=rows[:1],
            rounds=2,
            reps=2,
            threads=1,
        )
    finally:
        store.close()

    # 2 variants x (1 discarded warm-up + 2 rounds x 2 reps) = 10
    # executions, 8 of which are samples: the warm-up happens once per
    # (variant, stage), inline, and only because the row is fast.
    assert len(seen) == 10
    check = Store(config.workspace.db_path)
    try:
        stored = sum(
            len(check.fetch_samples(run_id, "small")) for run_id in result.runs
        )
    finally:
        check.close()
    assert stored == 8


def _pipeline_run(store: Store, project_name: str, commit: str) -> int:
    """Insert a finished pipeline run with two stages at two inputs."""
    hardware = store.hardware_id("host", "cpu", 8)
    run = store.insert_run(
        project=project_name,
        source_commit=commit,
        variant=commit,
        granularity="pipeline",
        hardware_id=hardware,
    )
    for input_id, total, linalg in (
        ("c60", 100.0, 20.0),
        ("c80", 400.0, 160.0),
    ):
        store.insert_sample(
            run_id=run,
            stage="total",
            binary="pipeline",
            value=total,
            wall_seconds=total,
            input_id=input_id,
        )
        for stage, value in (("linalg", linalg), ("sieving", total - linalg)):
            store.insert_sample(
                run_id=run,
                stage=stage,
                binary="pipeline",
                value=value,
                cpu_seconds=value,
                input_id=input_id,
                metric="phase",
            )
    store.finish_run(run)
    return run


def test_projection_uses_measured_shares(project: Path) -> None:
    """A stage of 40% that gets 2x faster buys 1.25x on the whole run."""
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        run_a = _pipeline_run(store, "demo", "a")
        run_b = _pipeline_run(store, "demo", "b")
        compare_runs(store, run_a, run_b)
        projection = project_mod.project_comparison(
            store, run_a, run_b, stage="linalg", speedup=2.0
        )
        # At c80 linalg is 160 of 400 = 40%.
        assert projection.share == pytest.approx(0.40)
        assert projection.shares_input == "c80"
        assert projection.projected_speedup == pytest.approx(1.25)
        assert "linalg" in project_mod.describe(projection)
    finally:
        store.close()


def test_projection_rejects_an_unknown_stage(project: Path) -> None:
    config = Config.load(project)
    store = Store(config.workspace.db_path)
    try:
        run_a = _pipeline_run(store, "demo", "a")
        run_b = _pipeline_run(store, "demo", "b")
        with pytest.raises(project_mod.ProjectionError, match="no comparison"):
            project_mod.project_comparison(
                store, run_a, run_b, stage="nope", speedup=2.0
            )
    finally:
        store.close()


def test_slow_runs_are_not_warmed_up(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run longer than warmup_below is kept, not repeated."""
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[run]\n", "[run]\nwarmup = 1\nwarmup_below = 0.001\n"
        ),
        encoding="utf-8",
    )
    _commit(project, "bound the warm-up by duration")
    config = Config.load(project)
    assert config.run.warmup_below == pytest.approx(0.001)

    calls: list[int] = []
    real = runner_mod.run_once

    def counting(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(runner_mod, "run_once", counting)
    store = Store(config.workspace.db_path)
    try:
        rows = load_suite(
            project / "suite.rc",
            metrics=config.metrics,
            regimes=config.policy.regimes,
        )
        run_campaign(
            store,
            config,
            variants=[
                Variant(ref="HEAD", label="baseline"),
                Variant(ref="HEAD", label="variant"),
            ],
            rows=rows[:1],
            rounds=1,
            reps=2,
            threads=1,
        )
    finally:
        store.close()
    # Every sample is well above 1 ms, so nothing is discarded: 2
    # variants x 1 round x 2 reps = 4 executions, 4 samples.
    assert len(calls) == 4


def test_a_variant_may_name_its_own_build_recipe(project: Path) -> None:
    """A Rust variant in a cmake project brings its own toolchain."""
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[run]\n",
            "[build.recipes.rust]\n"
            'build_cmd = ["rustc", "-O", "-o", "@BUILD@/bench",'
            ' "@SRC@/bench.c"]\n\n[run]\n',
        ),
        encoding="utf-8",
    )
    config = Config.load(project)
    assert set(config.recipes) == {"rust"}
    assert config.recipe_for(Variant(ref="HEAD", label="a")) is config.build
    rust = config.recipe_for(Variant(ref="HEAD", label="b", recipe="rust"))
    assert rust.build_cmd[0] == "rustc"
    assert rust.mode == config.build.mode


def test_recipe_fields_inherit_from_the_default_build(project: Path) -> None:
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[run]\n",
            "[build.recipes.rust]\n"
            'build_cmd = ["cargo", "build", "--release"]\n\n[run]\n',
        ),
        encoding="utf-8",
    )
    rust = Config.load(project).recipes["rust"]
    assert rust.mode == "local"
    assert rust.env == {}


def test_an_unknown_recipe_is_rejected(project: Path) -> None:
    config = Config.load(project)
    with pytest.raises(ConfigError):
        config.recipe_for(Variant(ref="HEAD", label="b", recipe="nope"))


def test_a_recipe_without_a_build_command_is_rejected(project: Path) -> None:
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[run]\n",
            "[build.recipes.empty]\nbuild_cmd = []\nconfigure_cmd = []\n\n"
            "[run]\n",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        Config.load(project)


def test_the_build_key_follows_the_recipe_in_use(project: Path) -> None:
    """Editing a recipe no variant uses must not invalidate a build tree."""
    before = Config.load(project).recipe_hash(Variant(ref="HEAD", label="a"))
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8").replace(
        "[run]\n",
        '[build.recipes.rust]\nbuild_cmd = ["cargo", "build"]\n\n[run]\n',
    )
    manifest.write_text(text, encoding="utf-8")
    config = Config.load(project)
    assert config.recipe_hash(Variant(ref="HEAD", label="a")) == before
    assert (
        config.recipe_hash(Variant(ref="HEAD", label="b", recipe="rust"))
        != before
    )


def test_fixtures_are_built_by_a_tree_that_has_their_inputs(
    project: Path,
) -> None:
    """A variant checkout without the fixture's inputs does not build it.

    A fixture is shared by the whole campaign, so it must be built by the
    variant that can build it and resolved for all of them.
    """
    from velo.build import BuildTree
    from velo.fixtures import FixtureSpec

    config = Config.load(project)
    spec = FixtureSpec(
        name="fb",
        command=("cc", "-o", "@OUT@/fb", "@SRC@/bench.c"),
        inputs=("bench.c",),
    )
    good = BuildTree(
        key="good",
        sha="0" * 40,
        src=project,
        tree=project / ".velo" / "build" / "good",
        variant=Variant(ref="HEAD", label="a"),
    )
    empty_src = project.parent / "empty-src"
    empty_src.mkdir()
    bad = BuildTree(
        key="bad",
        sha="1" * 40,
        src=empty_src,
        tree=project / ".velo" / "build" / "bad",
        variant=Variant(ref="HEAD", label="b"),
    )
    good.tree.mkdir(parents=True, exist_ok=True)
    bad.tree.mkdir(parents=True, exist_ok=True)
    directory = campaign_mod._fixture_from_any_tree(
        config.workspace, config, [bad, good], spec, 1
    )
    assert (directory / "fb").is_file()


def test_a_recipe_owns_a_checkout(tmp_path: Path) -> None:
    """Naming the checkout selects the toolchain; no flag needed."""
    project = make_project(tmp_path / "proj")
    other = make_project(tmp_path / "other")
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[run]\n",
            '[build.recipes.rust]\nrepo = "../other"\n'
            'build_cmd = ["cargo", "build"]\n\n[run]\n',
        ),
        encoding="utf-8",
    )
    config = Config.load(project)
    rust = config.recipe_for(
        Variant(ref="HEAD", label="b", source_repo="../other")
    )
    assert rust.build_cmd[0] == "cargo"
    # a variant without a recipe in the project's own checkout keeps [build]
    assert config.recipe_for(Variant(ref="HEAD", label="a")) is config.build
    assert other.exists()


def test_a_fixture_variant_builds_what_the_arms_cannot(
    tmp_path: Path,
) -> None:
    """A campaign can name a variant whose only job is making fixtures.

    The arms are two refs of a checkout without the fixture's input, so
    without the extra variant the campaign would fail before its first
    row; the variant is built, used for the fixture, and never measured.
    """
    project = make_project(tmp_path / "proj")
    aux = make_project(tmp_path / "aux")
    (aux / "extra.txt").write_text("fixture input\n", encoding="utf-8")
    _commit(aux, "add fixture input")
    config = Config.load(project)
    rows = load_suite(
        project / "suite.rc",
        metrics=config.metrics,
        regimes=config.policy.regimes,
    )
    store = Store(config.workspace.db_path)
    try:
        result = run_campaign(
            store,
            config,
            variants=[
                Variant(ref="HEAD", label="a"),
                Variant(ref="HEAD", label="b"),
            ],
            rows=[rows[0]],
            rounds=1,
            reps=1,
            threads=1,
            note="fixture variant",
            force=True,
            fixture_specs=[
                FixtureSpec(
                    name="aux",
                    command=("cp", "@SRC@/extra.txt", "@OUT@/extra.txt"),
                    inputs=("extra.txt",),
                )
            ],
            fixture_variant=Variant(
                ref="HEAD", label="fixtures", source_repo="../aux"
            ),
        )
    finally:
        store.close()
    assert result.runs
    built = list(config.workspace.fixtures_dir.glob("*/extra.txt"))
    assert built, "the fixture variant did not build the fixture"
