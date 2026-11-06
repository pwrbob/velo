from pathlib import Path

from velo import build, runner
from velo.config import Config
from velo.model import BenchRow, Variant


def test_builds_and_runs(project: Path) -> None:
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    assert tree.binary("bench").is_file()
    row = BenchRow(
        name="small",
        binary="bench",
        args=("--workload", "10000"),
        phase="compute",
        regime="small",
    )
    sample = runner.run_once(config.workspace, config, tree, row, threads=1)
    assert sample.value > 0
    assert sample.unit == "s"
    assert sample.exit_code == 0


def test_build_key_covers_flags_and_env(project: Path) -> None:
    config = Config.load(project)
    first = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="a")
    )
    second = build.ensure_built(
        config.workspace,
        config,
        Variant(ref="HEAD", label="b", build_flags="-O2"),
    )
    assert first.key != second.key
    assert first.sha == second.sha


def test_regex_metric_from_run(project: Path) -> None:
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    row = BenchRow(
        name="count",
        binary="bench",
        args=("--workload", "5000"),
        metric="fast",
    )
    sample = runner.run_once(config.workspace, config, tree, row, threads=1)
    assert sample.value > 0
    assert sample.unit == "ops"


def test_build_flags_and_env_tokens(project: Path) -> None:
    from conftest import git

    (project / "probe.sh").write_text(
        '#!/bin/sh\nprintf "%s|%s" "$1" "$FLAG_VALUE" > "$2/probe.txt"\n',
        encoding="utf-8",
    )
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8")
    text = text.replace(
        '[build]\nmode = "local"',
        '[build]\nmode = "local"\nenv = { FLAG_VALUE = "from-env" }',
    )
    text = text.replace(
        'build_cmd = ["cc", "-O2", "-o", "@BUILD@/bench", "@SRC@/bench.c"]',
        'build_cmd = ["sh", "probe.sh", "@FLAGS@", "@BUILD@"]',
    )
    manifest.write_text(text, encoding="utf-8")
    git(project, "add", ".")
    git(
        project,
        "-c",
        "user.email=dev@example.com",
        "-c",
        "user.name=dev",
        "commit",
        "-q",
        "-m",
        "probe",
    )
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace,
        config,
        Variant(ref="HEAD", label="flags", build_flags="-O9"),
    )
    assert (tree.tree / "probe.txt").read_text(encoding="utf-8") == (
        "-O9|from-env"
    )


def test_variant_env_changes_build_key_and_output(project: Path) -> None:
    from conftest import git

    (project / "probe.sh").write_text(
        '#!/bin/sh\nprintf "%s" "$FLAG_VALUE" > "$2/probe.txt"\n',
        encoding="utf-8",
    )
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8").replace(
        'build_cmd = ["cc", "-O2", "-o", "@BUILD@/bench", "@SRC@/bench.c"]',
        'build_cmd = ["sh", "probe.sh", "", "@BUILD@"]',
    )
    manifest.write_text(text, encoding="utf-8")
    git(project, "add", ".")
    git(
        project,
        "-c",
        "user.email=dev@example.com",
        "-c",
        "user.name=dev",
        "commit",
        "-q",
        "-m",
        "variant env probe",
    )
    config = Config.load(project)
    default = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="default")
    )
    env_tree = build.ensure_built(
        config.workspace,
        config,
        Variant(ref="HEAD", label="env", env={"FLAG_VALUE": "variant-env"}),
    )
    assert default.key != env_tree.key
    assert (env_tree.tree / "probe.txt").read_text(encoding="utf-8") == (
        "variant-env"
    )
