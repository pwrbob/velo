"""Plugin discovery and loading."""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest

from velo.plugins import PluginError, load, load_all


def _entry(name: str, value: object) -> Mock:
    entry = Mock()
    entry.name = name
    entry.load.return_value = value
    return entry


def test_load_returns_named_entry_point() -> None:
    with patch("velo.plugins.entry_points", return_value=[_entry("a", 1)]):
        assert load("velo.metrics", "a") == 1


def test_load_unknown_raises_plugin_error() -> None:
    with (
        patch("velo.plugins.entry_points", return_value=[_entry("a", 1)]),
        pytest.raises(PluginError, match="no plugin 'b' in group"),
    ):
        load("velo.metrics", "b")


def test_load_all_returns_every_entry_point() -> None:
    with patch(
        "velo.plugins.entry_points",
        return_value=[_entry("a", 1), _entry("b", 2)],
    ):
        assert load_all("velo.metrics") == [1, 2]


def test_load_all_empty_group_returns_empty() -> None:
    with patch("velo.plugins.entry_points", return_value=[]):
        assert load_all("velo.metrics") == []
