"""Thin wrapper around the container runtime.

All container runs mount the workspace's build tree at ``/scratch/build``
and its scratch directory at ``/scratch``. Inside the container the
temp, home, and cache variables point under ``/scratch`` too, so the
image never decides where scratch lives.

Projects add runtime flags through ``[run].docker_args`` (device
passthrough, IPC/shm sizing, network mode) and extra bind mounts through
``[run].extra_volumes``. A run may also ask for a private scratch
subdirectory so concurrent or interleaved runs cannot share ``/tmp``.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path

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
    docker_args: Sequence[str] = (),
    extra_volumes: Sequence[str] = (),
    scratch: str | None = None,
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
        docker_args: Extra arguments inserted before the image reference,
            e.g. ``["--runtime=nvidia", "--shm-size=2g"]``.
        extra_volumes: Extra bind mounts as ``HOST:CONTAINER`` strings;
            relative host paths resolve against the project root.
        scratch: Optional scratch subdirectory name. When set, TMPDIR and
            HOME point at a private directory under the workspace
            scratch mount, so interleaved runs cannot collide.

    Returns:
        The completed process.

    Raises:
        ContainerError: When docker cannot be executed.
    """
    workspace.ensure()
    if scratch:
        # Inside the container the mount root is /scratch, so the paths
        # advertised below are /scratch/tmp/<scratch> and
        # /scratch/home/<scratch>; the host side must be the same
        # relative path under the mounted directory.
        name = f"tmp/{scratch}"
        home = f"home/{scratch}"
        target = workspace.tmp_dir / "tmp" / scratch
        home_dir = workspace.tmp_dir / "home" / scratch
    else:
        name, home = "tmp", "home"
        target = workspace.tmp_dir / "tmp"
        home_dir = workspace.tmp_dir / "home"
    # The child gets TMPDIR and HOME under the scratch mount; they must
    # exist before the container starts (a build step such as autoconf's
    # config.guess fails outright otherwise).
    target.mkdir(parents=True, exist_ok=True)
    home_dir.mkdir(parents=True, exist_ok=True)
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
        f"TMPDIR={CONTAINER_SCRATCH_MOUNT}/{name}",
        "-e",
        f"HOME={CONTAINER_SCRATCH_MOUNT}/{home}",
        "-e",
        f"XDG_CACHE_HOME={CONTAINER_SCRATCH_MOUNT}/cache/xdg",
        "-e",
        f"XDG_DATA_HOME={CONTAINER_SCRATCH_MOUNT}/cache/xdg-data",
        "-e",
        f"XDG_CONFIG_HOME={CONTAINER_SCRATCH_MOUNT}/cache/xdg-config",
    ]
    if gpus:
        argv.extend(["--gpus", gpus])
    for volume in extra_volumes:
        argv.extend(["-v", _absolute_volume(workspace, volume)])
    for key, value in (env or {}).items():
        argv.extend(["-e", f"{key}={value}"])
    argv.extend(docker_args)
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


def _absolute_volume(workspace: Workspace, volume: str) -> str:
    """Resolve the host side of a mount relative to the project root."""
    host, sep, rest = volume.partition(":")
    if not sep:
        return volume
    path = Path(host)
    if not path.is_absolute():
        path = (workspace.root / path).resolve()
    return f"{path}:{rest}"
