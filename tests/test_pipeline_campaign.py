"""Validation tests for pipeline campaigns."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import make_project
from velo import pipeline
from velo.config import Config
from velo.model import Variant
from velo.store import Store

PIPELINE_SECTION = """
[pipeline]
command = ["sh", "-c", "printf 'done\\n'"]
"""


def _project(tmp_path: Path) -> Path:
    project = make_project(tmp_path / "proj")
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8") + PIPELINE_SECTION,
        encoding="utf-8",
    )
    return project


def test_pipeline_campaign_needs_two_variants(tmp_path: Path) -> None:
    project = _project(tmp_path)
    config = Config.load(project)
    store = Store(config.workspace.db_path / "bench.db")
    try:
        with pytest.raises(ValueError, match="needs a baseline"):
            pipeline.run_pipeline_campaign(
                store,
                config,
                variants=[Variant(ref="HEAD", label="only")],
                inputs={"a": "input"},
            )
    finally:
        store.close()


def test_pipeline_campaign_needs_inputs(tmp_path: Path) -> None:
    project = _project(tmp_path)
    config = Config.load(project)
    store = Store(config.workspace.db_path / "bench.db")
    try:
        with pytest.raises(ValueError, match="needs at least one input"):
            pipeline.run_pipeline_campaign(
                store,
                config,
                variants=[
                    Variant(ref="HEAD", label="a"),
                    Variant(ref="HEAD", label="b"),
                ],
                inputs={},
            )
    finally:
        store.close()
