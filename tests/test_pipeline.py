from pathlib import Path

from conftest import git
from velo import build, pipeline
from velo.config import Config
from velo.model import Variant

CAMPAIGN_PIPELINE = """
[pipeline]
command = ["sh", "-c", "printf 'phase done\\n'"]
"""

EXTRACT_MODULE = """\
def extract(*, workdir, stdout, stderr):
    return {"parse": 0.5, "write": 0.25}
"""


def _prepare(project: Path, extra: str) -> None:
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8") + extra, encoding="utf-8"
    )
    (project / "extract.py").write_text(EXTRACT_MODULE, encoding="utf-8")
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
        "pipeline",
    )


def test_pipeline_once_without_extractor(project: Path) -> None:
    _prepare(project, CAMPAIGN_PIPELINE)
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    wall, code, phases, tail = pipeline.run_pipeline_once(
        config.workspace, config, tree, inputs={}, threads=1
    )
    assert code == 0
    assert wall >= 0
    assert phases == {}
    assert "phase done" in tail


def test_pipeline_once_with_extractor(project: Path) -> None:
    extra = (
        CAMPAIGN_PIPELINE
        + '\n[phases]\norder = ["parse", "write"]\n'
        + 'extractor = "extract:extract"\n'
    )
    _prepare(project, extra)
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    _, code, phases, _ = pipeline.run_pipeline_once(
        config.workspace, config, tree, inputs={}, threads=1
    )
    assert code == 0
    assert {name: phase.value for name, phase in phases.items()} == {
        "parse": 0.5,
        "write": 0.25,
    }
