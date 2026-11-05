"""Plugin discovery through Python entry points.

The manifest covers the common cases; a project that needs a custom
parser, build backend, phase extractor, or environment probe registers
an entry point and names it in the manifest.
"""

from __future__ import annotations

from importlib.metadata import EntryPoint, entry_points
from typing import Any


class PluginError(RuntimeError):
    """Raised when a named plugin cannot be found."""


def _entry_points(group: str) -> list[EntryPoint]:
    return list(entry_points(group=group))


def load(group: str, name: str) -> Any:
    """Load one plugin by entry-point name.

    Args:
        group: Entry-point group (for example ``velo.metrics``).
        name: Entry-point name.

    Returns:
        The loaded object.

    Raises:
        PluginError: When no entry point matches.
    """
    for entry in _entry_points(group):
        if entry.name == name:
            return entry.load()
    known = sorted(entry.name for entry in _entry_points(group))
    raise PluginError(f"no plugin {name!r} in group {group!r}; known: {known}")


def load_all(group: str) -> list[Any]:
    """Load every plugin in an entry-point group."""
    return [entry.load() for entry in _entry_points(group)]
