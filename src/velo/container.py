"""Thin wrapper around the container runtime.

All container runs mount the workspace's build tree at ``/scratch/build``
and its scratch directory at ``/scratch``. Inside the container the
temp, home, and cache variables point under ``/scratch`` too, so the
image never decides where scratch lives.
"""

from __future__ import annotations

import os
import subprocess

from velo.workspace import Workspace

CONTAINER_BUILD_MOUNT = "/scratch/build"
CONTAINER_SCRATCH_MOUNT = "/scratch"


class ContainerError(RuntimeError):
    """Raised when a container command fails or docker is missing."""


def available() -> bool:
    """Return True when a docker CLI is runnable."""
    try:
        result = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def image_digest(image: str) -> str:
    """Return the local image id for a tag, or the tag itself."""
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return image
    return result.stdout.strip() or image


def run(
    image: str,
    command: str,
    *,
    workspace: Workspace,
    workdir: str,
    env: dict[str, str] | None = None,
    gpus: str | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one shell command inside the project's container sandbox.

    Args:
        image: Image reference.
        command: Shell command (executed with ``sh -lc``).
        workspace: Workspace providing the mounts.
        workdir: Container working directory.
        env: Extra environment variables (TMPDIR/HOME are always set).
        gpus: Optional ``--gpus`` device specification.
        timeout: Optional timeout in seconds.

    Returns:
        The completed process.

    Raises:
        ContainerError: When docker cannot be executed.
    """
    workspace.ensure()
    argv = [
        "docker",
        "run",
        "--rm",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-v",
        f"{workspace.build_dir}:{CONTAINER_BUILD_MOUNT}",
        "-v",
        f"{workspace.tmp_dir}:{CONTAINER_SCRATCH_MOUNT}",
        "-v",
        f"{workspace.fixtures_dir}:/scratch/fixtures",
        "-w",
        workdir,
        "-e",
        f"TMPDIR={CONTAINER_SCRATCH_MOUNT}/tmp",
        "-e",
        f"HOME={CONTAINER_SCRATCH_MOUNT}/home",
        "-e",
        f"XDG_CACHE_HOME={CONTAINER_SCRATCH_MOUNT}/cache/xdg",
        "-e",
        f"XDG_DATA_HOME={CONTAINER_SCRATCH_MOUNT}/cache/xdg-data",
        "-e",
        f"XDG_CONFIG_HOME={CONTAINER_SCRATCH_MOUNT}/cache/xdg-config",
    ]
    if gpus:
        argv.extend(["--gpus", gpus])
    for key, value in (env or {}).items():
        argv.extend(["-e", f"{key}={value}"])
    argv.extend([image, "sh", "-lc", command])
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContainerError(f"failed to run docker: {exc}") from exc
