"""Workspace discovery, path resolution, and child-process isolation.

A velo workspace is the directory containing ``velo.toml``. Every piece
of runtime state resolves under it; children receive temporary and
cache variables that point inside it, so no run leaks into the home
directory or the global temp directory.
"""

from __future__ import annotations

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

MANIFEST_NAME = "velo.toml"
DEFAULT_STATE_DIR = ".velo"
FORBIDDEN_ROOTS = (
    Path("/tmp"),
    Path("/var/tmp"),
    Path("/run"),
    Path("/dev/shm"),
)


class WorkspaceError(RuntimeError):
    """Raised when a workspace path violates the self-containment rules."""


class WorkspaceLocked(WorkspaceError):
    """Raised when another process holds the workspace lock."""


def _is_within(path: Path, root: Path) -> bool:
    """Return True when ``path`` is ``root`` or below it."""
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _forbidden(path: Path) -> bool:
    """Return True when ``path`` is an ambient temp directory."""
    resolved = path.resolve()
    for root in FORBIDDEN_ROOTS:
        if resolved == root or _is_within(resolved, root):
            return True
    return False


def find_project_root(start: Path | None = None) -> Path:
    """Walk up from ``start`` until a manifest is found.

    Args:
        start: Directory to start from (defaults to the current
            working directory).

    Returns:
        The directory containing ``velo.toml``.

    Raises:
        WorkspaceError: When no manifest exists in any parent.
    """
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / MANIFEST_NAME).is_file():
            return candidate
    raise WorkspaceError(
        f"no {MANIFEST_NAME} found in {current} or any parent directory"
    )


@dataclass(frozen=True)
class Workspace:
    """Resolved workspace paths.

    Attributes:
        root: Project root (the directory containing the manifest).
        state_dir: Root of all runtime state.
    """

    root: Path
    state_dir: Path

    @classmethod
    def load(
        cls, root: Path | str | None = None, state: str | None = None
    ) -> Workspace:
        """Resolve and validate a workspace.

        Args:
            root: Project root; discovered from the current directory
                when omitted.
            state: State directory override (relative to root or
                absolute). Must resolve inside the project root.

        Returns:
            A validated workspace.

        Raises:
            WorkspaceError: On any self-containment violation.
        """
        project_root = (
            Path(root).resolve() if root is not None else find_project_root()
        )
        if not (project_root / MANIFEST_NAME).is_file():
            raise WorkspaceError(f"{project_root} has no {MANIFEST_NAME}")
        if _forbidden(project_root):
            raise WorkspaceError(
                f"project root {project_root} is an ambient temp directory"
            )
        state_path = Path(state) if state else Path(DEFAULT_STATE_DIR)
        if not state_path.is_absolute():
            state_path = project_root / state_path
        state_path = state_path.resolve()
        if not _is_within(state_path, project_root):
            raise WorkspaceError(
                f"state directory {state_path} is outside the project"
                f" root {project_root}"
            )
        if _forbidden(state_path):
            raise WorkspaceError(
                f"state directory {state_path} is an ambient temp directory"
            )
        return cls(root=project_root, state_dir=state_path)

    @property
    def manifest_path(self) -> Path:
        """Path of the project manifest."""
        return self.root / MANIFEST_NAME

    @property
    def db_path(self) -> Path:
        """Path of the SQLite store."""
        return self.state_dir / "bench.db"

    @property
    def build_dir(self) -> Path:
        """Directory holding per-variant build trees."""
        return self.state_dir / "build"

    @property
    def tmp_dir(self) -> Path:
        """Scratch directory for velo and every child process."""
        return self.state_dir / "tmp"

    @property
    def fixtures_dir(self) -> Path:
        """Directory holding prepared artifacts."""
        return self.state_dir / "fixtures"

    @property
    def cache_dir(self) -> Path:
        """Directory holding tool caches."""
        return self.state_dir / "cache"

    @property
    def logs_dir(self) -> Path:
        """Directory for campaign logs."""
        return self.state_dir / "logs"

    @property
    def reports_dir(self) -> Path:
        """Directory for generated reports."""
        return self.state_dir / "reports"

    def ensure(self) -> Workspace:
        """Create the workspace directories.

        Returns:
            The workspace, for chaining.
        """
        for path in (
            self.state_dir,
            self.build_dir,
            self.tmp_dir,
            self.fixtures_dir,
            self.cache_dir,
            self.logs_dir,
            self.reports_dir,
            self.tmp_dir / "home",
            self.cache_dir / "uv",
            self.cache_dir / "cargo",
            self.cache_dir / "ccache",
            self.cache_dir / "xdg",
            self.cache_dir / "xdg-data",
            self.cache_dir / "xdg-config",
            self.cache_dir / "docker",
            self.cache_dir / "pip",
            self.cache_dir / "go",
            self.cache_dir / "sccache",
        ):
            path.mkdir(parents=True, exist_ok=True)
        return self

    def child_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Environment for child processes, isolated inside the workspace.

        Args:
            extra: Variables to add or override.

        Returns:
            A copy of the current environment with temp, home, and cache
            variables redirected under the workspace.
        """
        self.ensure()
        env = dict(os.environ)
        env.update(
            {
                "TMPDIR": str(self.tmp_dir),
                "TEMP": str(self.tmp_dir),
                "TMP": str(self.tmp_dir),
                "HOME": str(self.tmp_dir / "home"),
                "XDG_CACHE_HOME": str(self.cache_dir / "xdg"),
                "XDG_DATA_HOME": str(self.cache_dir / "xdg-data"),
                "XDG_CONFIG_HOME": str(self.cache_dir / "xdg-config"),
                "UV_CACHE_DIR": str(self.cache_dir / "uv"),
                "CARGO_HOME": str(self.cache_dir / "cargo"),
                "CCACHE_DIR": str(self.cache_dir / "ccache"),
                "SCCACHE_DIR": str(self.cache_dir / "sccache"),
                "PIP_CACHE_DIR": str(self.cache_dir / "pip"),
                "GOCACHE": str(self.cache_dir / "go"),
                "DOCKER_CONFIG": str(self.cache_dir / "docker"),
            }
        )
        if extra:
            env.update(extra)
        return env

    @contextmanager
    def lock(self, name: str = "campaign") -> Iterator[None]:
        """Take an exclusive, non-blocking lock in the workspace.

        Args:
            name: Lock name; campaigns use ``campaign``.

        Raises:
            WorkspaceLocked: When another process holds the same lock.
        """
        self.ensure()
        path = self.state_dir / f"{name}.lock"
        handle = path.open("w", encoding="utf-8")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            handle.close()
            raise WorkspaceLocked(f"another velo process holds {path}") from exc
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
            handle.close()

    def relative(self, path: Path) -> str:
        """Render a path relative to the project root when possible."""
        resolved = path.resolve()
        try:
            return str(resolved.relative_to(self.root.resolve()))
        except ValueError:
            return str(resolved)


def check_environment(ws: Workspace) -> list[str]:
    """Return self-containment problems found in the current environment.

    Args:
        ws: The workspace to check.

    Returns:
        A list of human-readable problems; empty means clean.
    """
    problems: list[str] = []
    if _forbidden(ws.root):
        problems.append(f"project root is an ambient temp dir: {ws.root}")
    if not _is_within(ws.state_dir, ws.root):
        problems.append(f"state dir is outside the project: {ws.state_dir}")
    if _forbidden(ws.state_dir):
        problems.append(f"state dir is an ambient temp dir: {ws.state_dir}")
    env = ws.child_env()
    for key in (
        "TMPDIR",
        "HOME",
        "XDG_CACHE_HOME",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "UV_CACHE_DIR",
        "CARGO_HOME",
        "CCACHE_DIR",
        "DOCKER_CONFIG",
    ):
        value = env.get(key)
        if value and not _is_within(Path(value), ws.state_dir):
            problems.append(f"{key} points outside the workspace: {value}")
    return problems
