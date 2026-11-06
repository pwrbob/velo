from pathlib import Path

import pytest

from velo.workspace import (
    Workspace,
    WorkspaceError,
    check_environment,
    find_project_root,
)


def test_discovers_root_from_subdirectory(project: Path) -> None:
    nested = project / "a" / "b"
    nested.mkdir(parents=True)
    assert find_project_root(nested) == project.resolve()


def test_load_creates_expected_layout(project: Path) -> None:
    workspace = Workspace.load(project)
    workspace.ensure()
    assert workspace.db_path == workspace.state_dir / "bench.db"
    assert workspace.tmp_dir.is_dir()
    assert workspace.build_dir.is_dir()


def test_state_dir_outside_root_is_rejected(project: Path) -> None:
    with pytest.raises(WorkspaceError):
        Workspace.load(project, state="../outside")


def test_child_env_points_inside_workspace(project: Path) -> None:
    workspace = Workspace.load(project)
    env = workspace.child_env()
    for key in (
        "TMPDIR",
        "HOME",
        "UV_CACHE_DIR",
        "CARGO_HOME",
        "DOCKER_CONFIG",
    ):
        value = Path(env[key])
        assert workspace.state_dir in value.parents


def test_check_environment_is_clean(project: Path) -> None:
    workspace = Workspace.load(project)
    assert check_environment(workspace) == []


def test_ambient_temp_root_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError):
        Workspace.load(Path("/tmp"), state="/tmp/velo-state")


def test_workspace_lock_is_exclusive(project: Path) -> None:
    from velo.workspace import WorkspaceLocked

    workspace = Workspace.load(project)
    with workspace.lock("campaign"):
        second = workspace.lock("campaign")
        try:
            second.__enter__()
        except WorkspaceLocked:
            pass
        else:
            raise AssertionError("expected WorkspaceLocked")
    with workspace.lock("campaign"):
        pass
