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
