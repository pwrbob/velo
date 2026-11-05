"""Self-containment and readiness checks."""

from __future__ import annotations

import shutil
from dataclasses import dataclass

from velo import container
from velo.config import Config
from velo.workspace import Workspace, check_environment


@dataclass(frozen=True)
class CheckReport:
    """Result of a doctor run."""

    problems: list[str]
    notes: list[str]

    @property
    def ok(self) -> bool:
        """True when no problems were found."""
        return not self.problems


def free_gib(path: Workspace) -> float:
    """Free space at the workspace, in GiB."""
    usage = shutil.disk_usage(
        path.state_dir if path.state_dir.exists() else path.root
    )
    return usage.free / (1024**3)


def run_checks(config: Config) -> CheckReport:
    """Check self-containment, build mode, and free space."""
    workspace = config.workspace
    problems = check_environment(workspace)
    notes = [
        f"project root: {workspace.root}",
        f"state dir:    {workspace.state_dir}",
        f"database:     {workspace.db_path}",
        f"build mode:   {config.build.mode}",
        f"source repo:  {config.source_repo}",
    ]
    if config.build.mode == "container":
        if not container.available():
            problems.append("container mode selected but docker is unavailable")
        elif config.build.image:
            notes.append(
                f"image digest: {container.image_digest(config.build.image)}"
            )
    if not config.source_repo.is_dir():
        problems.append(f"source repo does not exist: {config.source_repo}")
    elif not (config.source_repo / ".git").exists():
        problems.append(
            f"source repo is not a git checkout: {config.source_repo}"
        )
    if not config.build.build_cmd and not config.build.configure_cmd:
        problems.append("[build] defines no configure_cmd or build_cmd")
    try:
        workspace.ensure()
        notes.append(f"free space:   {free_gib(workspace):.1f} GiB")
    except OSError as exc:
        problems.append(f"cannot create workspace directories: {exc}")
    return CheckReport(problems=problems, notes=notes)
