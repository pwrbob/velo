from pathlib import Path

from velo import build, fixtures
from velo.config import Config
from velo.model import Variant


def test_parse_fixtures_rc() -> None:
    specs = fixtures.parse_fixtures_rc(
        "a = sh -c 'touch @OUT@/x' | inputs=one.txt,two.txt\n"
    )
    assert specs[0].name == "a"
    assert specs[0].inputs == ("one.txt", "two.txt")


def test_spec_key_depends_on_inputs(tmp_path: Path) -> None:
    (tmp_path / "one.txt").write_text("1", encoding="utf-8")
    spec = fixtures.FixtureSpec(
        name="a", command=("echo",), inputs=("one.txt",)
    )
    first = fixtures.spec_key(spec, tmp_path)
    (tmp_path / "one.txt").write_text("2", encoding="utf-8")
    assert fixtures.spec_key(spec, tmp_path) != first


def test_ensure_fixture_builds_once(project: Path) -> None:
    config = Config.load(project)
    tree = build.ensure_built(
        config.workspace, config, Variant(ref="HEAD", label="baseline")
    )
    spec = fixtures.FixtureSpec(
        name="artifact",
        command=("sh", "-c", "mkdir -p @OUT@ && echo data > @OUT@/artifact"),
    )
    out = fixtures.ensure_fixture(
        config.workspace, config, tree, spec, threads=1
    )
    assert (out / "artifact").is_file()
    marker = out / ".built"
    assert marker.is_file()
    again = fixtures.ensure_fixture(
        config.workspace, config, tree, spec, threads=1
    )
    assert again == out
