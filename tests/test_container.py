"""Container-mode integration tests.

These are skipped unless docker is available and the test image is
present locally. They exercise the real build and run path, including
CPU accounting inside the container.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from conftest import git, make_project
from velo import build, container, runner
from velo.config import Config
from velo.model import BenchRow, Variant

IMAGE = "gcc:latest"


def _image_available() -> bool:
    if not container.available():
        return False
    result = subprocess.run(
        ["docker", "image", "inspect", IMAGE],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


pytestmark = pytest.mark.skipif(
    not _image_available(),
    reason=f"docker or image {IMAGE} is unavailable",
)


def _container_project(tmp_path: Path) -> Path:
    project = make_project(tmp_path / "proj")
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8")
    text = text.replace(
        'mode = "local"',
        f'mode = "container"\nimage = "{IMAGE}"',
    )
    text = text.replace(
        "[run]\ntokens",
        f'[run]\nimage = "{IMAGE}"\ncontainer_workdir = "/scratch"\ntokens',
    )
    manifest.write_text(text, encoding="utf-8")
    git(project, "add", "velo.toml")
    git(
        project,
        "-c",
        "user.email=dev@example.com",
        "-c",
        "user.name=dev",
        "commit",
        "-q",
        "-m",
        "container mode",
    )
    return project


def test_container_build_and_run(tmp_path: Path) -> None:
    project = _container_project(tmp_path)
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    assert tree.binary("bench").is_file()
    row = BenchRow(
        name="small",
        binary="bench",
        args=("--workload", "100000000"),
        phase="compute",
        regime="small",
    )
    sample = runner.run_once(config.workspace, config, tree, row, threads=1)
    assert sample.value > 0
    assert sample.cpu is not None
    assert sample.cpu > 0


def test_container_cpu_metric(tmp_path: Path) -> None:
    project = _container_project(tmp_path)
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    row = BenchRow(
        name="cpu",
        binary="bench",
        args=("--workload", "100000000"),
        metric="cpu",
    )
    sample = runner.run_once(config.workspace, config, tree, row, threads=1)
    assert sample.value > 0
    assert sample.unit == "s"
