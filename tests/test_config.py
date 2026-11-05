from pathlib import Path

import pytest

from velo.config import Config, ConfigError


def test_loads_defaults(project: Path) -> None:
    config = Config.load(project)
    assert config.project.name == "demo"
    assert config.build.mode == "local"
    assert config.state_dir == ".velo"
    assert config.metric("wall").kind == "wall"
    assert config.metric("fast").regex == "checksum=([0-9]+)"
    assert config.policy.require_large_regime is True
    assert config.policy.logbook["accept"] == "IMPROVEMENTS.md"


def test_unknown_top_level_key_is_rejected(project: Path) -> None:
    manifest = project / "velo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8") + "\n[bogus]\nx = 1\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="unknown keys"):
        Config.load(project)


def test_custom_metric_kind_is_allowed(project: Path) -> None:
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8").replace(
        'wall = { kind = "wall" }', 'wall = { kind = "plugin_kind" }'
    )
    manifest.write_text(text, encoding="utf-8")
    assert Config.load(project).metric("wall").kind == "plugin_kind"


def test_regex_metric_needs_pattern(project: Path) -> None:
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8").replace(
        'fast = { kind = "regex", regex = "checksum=([0-9]+)", unit = "ops" }',
        'fast = { kind = "regex" }',
    )
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="regex is required"):
        Config.load(project)


def test_bad_regime_is_rejected(project: Path) -> None:
    manifest = project / "velo.toml"
    text = manifest.read_text(encoding="utf-8").replace(
        'regimes = ["small", "large"]', 'regimes = ["tiny"]'
    )
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="regimes"):
        Config.load(project)


def test_config_hash_is_stable(project: Path) -> None:
    first = Config.load(project).config_hash
    assert first == Config.load(project).config_hash
