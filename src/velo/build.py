"""Building a variant from a git ref into a cached build tree.

A variant is ``(source_commit, build_flags, env, source_repo)``. Its
build key hashes all of them plus the manifest fields that shape a build
tree, so two experiments that differ only in a flag or an environment
variable get distinct trees, while editing an unrelated manifest section
(for example a policy threshold) keeps existing trees valid.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shlex
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from velo import container, plugins
from velo.config import Config
from velo.model import Variant
from velo.tokens import expand
from velo.workspace import Workspace

logger = logging.getLogger(__name__)


class BuildError(RuntimeError):
    """Raised when a ref cannot be exported or built."""


@dataclass(frozen=True)
class BuildTree:
    """A built variant.

    Attributes:
        key: Stable build key.
        sha: Full source commit.
        src: Exported source tree on the host.
        tree: Build tree on the host.
        variant: The variant this tree belongs to.
        repo: Source checkout the ref was resolved in.
    """

    key: str
    sha: str
    src: Path
    tree: Path
    variant: Variant
    repo: Path | None = None

    def binary(self, relative: str) -> Path:
        """Host path of a binary relative to the build tree."""
        return self.tree / relative


def resolve_ref(repo: Path, ref: str) -> str:
    """Resolve a git ref to its full commit sha.

    Raises:
        BuildError: When the ref does not resolve.
    """
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise BuildError(
            f"cannot resolve ref {ref!r} in {repo}: {result.stderr}"
        )
    return result.stdout.strip()


def commit_time(repo: Path, sha: str) -> str | None:
    """Author date of a commit as ISO 8601, or None."""
    result = subprocess.run(
        ["git", "-C", str(repo), "show", "-s", "--format=%aI", sha],
        capture_output=True,
        text=True,
        check=False,
    )
    value = result.stdout.strip()
    return value or None


def build_key(
    sha: str,
    *,
    flags: str = "",
    env: dict[str, str] | None = None,
    config_hash: str = "",
    repo: str = "",
) -> str:
    """Stable key for a variant's build tree."""
    payload = json.dumps(
        {
            "sha": sha,
            "flags": flags,
            "env": dict(sorted((env or {}).items())),
            "config": config_hash,
            "repo": repo,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def export_source(repo: Path, sha: str, destination: Path, tmp: Path) -> None:
    """Export a commit's tree to ``destination`` without touching /tmp.

    Args:
        repo: Source git checkout.
        sha: Full commit sha.
        destination: Directory to create and fill.
        tmp: Workspace scratch directory for the intermediate tarball.

    Raises:
        BuildError: When git or tar fails.
    """
    if destination.is_dir() and any(destination.iterdir()):
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=tmp, suffix=".tar", delete=False
    ) as handle:
        tar_path = Path(handle.name)
        result = subprocess.run(
            ["git", "-C", str(repo), "archive", "--format=tar", sha],
            stdout=handle,
            stderr=subprocess.PIPE,
            check=False,
        )
    if result.returncode != 0:
        tar_path.unlink(missing_ok=True)
        raise BuildError(
            f"git archive {sha[:9]} failed:"
            f" {result.stderr.decode('utf-8', 'replace')}"
        )
    destination.mkdir(exist_ok=True)
    with tarfile.open(tar_path) as archive:
        archive.extractall(destination, filter="data")
    tar_path.unlink(missing_ok=True)


def _run_local(
    argv: list[str],
    workspace: Workspace,
    where: str,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            argv,
            cwd=workspace.root,
            env=workspace.child_env(extra_env),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise BuildError(f"{where}: cannot execute {argv[0]!r}: {exc}") from exc


def _tail(proc: subprocess.CompletedProcess[str], lines: int = 20) -> str:
    text = (proc.stdout or "") + (proc.stderr or "")
    return "\n".join(text.strip().splitlines()[-lines:])


def expand_command(
    command: tuple[str, ...],
    context: dict[str, object],
    targets: tuple[str, ...],
) -> list[str]:
    """Expand one manifest command into an argument list.

    A token that is exactly ``@TARGETS@`` splices: it becomes one
    argument per entry of ``[build].targets``, which is what
    ``cmake --target a b`` and ``make a b`` expect. Any other token
    expands in place.

    Args:
        command: Command from the manifest.
        context: Values for ``expand``.
        targets: Values for ``@TARGETS@``.

    Returns:
        The expanded argument list.
    """
    argv: list[str] = []
    for token in command:
        if token == "@TARGETS@":
            argv.extend(targets)
            continue
        argv.append(expand(token, **context))  # type: ignore[arg-type]
    return argv


def ensure_built(
    workspace: Workspace,
    config: Config,
    variant: Variant,
    *,
    force: bool = False,
) -> BuildTree:
    """Ensure a variant is exported and built, returning its tree.

    Args:
        workspace: Project workspace.
        config: Project manifest.
        variant: Variant to build.
        force: Rebuild even when the marker exists.

    Returns:
        The built tree.

    Raises:
        BuildError: When the ref is unknown or the build fails.
    """
    recipe = config.recipe_for(variant)
    if not recipe.build_cmd and not recipe.configure_cmd:
        raise BuildError(
            f"recipe {variant.recipe or '[build]'!r} defines no"
            " configure_cmd or build_cmd"
        )
    repo = config.repo_for(variant)
    if not (repo / ".git").exists():
        raise BuildError(f"source_repo is not a git checkout: {repo}")
    sha = resolve_ref(repo, variant.ref)
    flags = variant.build_flags or recipe.flags
    build_env = {**recipe.env, **variant.env}
    key = build_key(
        sha,
        flags=flags,
        env=variant.env,
        config_hash=(
            f"{config.build_config_hash}:{config.recipe_hash(variant)}"
        ),
        repo=str(repo),
    )
    src = workspace.build_dir / f"{key}.src"
    tree = workspace.build_dir / key
    marker = tree / ".built"
    if marker.is_file() and not force:
        return BuildTree(
            key=key, sha=sha, src=src, tree=tree, variant=variant, repo=repo
        )

    workspace.ensure()
    export_source(repo, sha, src, workspace.tmp_dir)
    tree.mkdir(parents=True, exist_ok=True)

    threads = str(os.cpu_count() or 1)
    extra = {
        name: value.format(key=key, sha=sha, threads=threads)
        for name, value in config.run.tokens.items()
    }
    extra["FLAGS"] = flags
    if recipe.mode == "local":
        context = {
            "threads": int(threads),
            "src": str(src),
            "build": str(tree),
            "extra": extra,
            "env": workspace.child_env(build_env),
        }
        for command in (recipe.configure_cmd, recipe.build_cmd):
            if not command:
                continue
            argv = expand_command(command, context, recipe.targets)
            logger.info("build %s: %s", key, " ".join(argv))
            proc = _run_local(
                argv,
                workspace,
                f"build {key}",
                build_env,
            )
            if proc.returncode != 0:
                raise BuildError(
                    f"build {key} failed ({' '.join(command)}):\n"
                    f"{_tail(proc)}"
                )
    elif recipe.mode == "container":
        if not recipe.image:
            raise BuildError(
                f"recipe {variant.recipe or '[build]'!r} has no image"
            )
        if not container.available():
            raise BuildError("container mode requires a running docker daemon")
        container_src = config.run.src_template.format(key=key, sha=sha)
        container_build = config.run.build_template.format(key=key, sha=sha)
        context = {
            "threads": int(threads),
            "src": container_src,
            "build": container_build,
            "extra": extra,
            "env": build_env,
        }
        parts: list[str] = []
        for command in (recipe.configure_cmd, recipe.build_cmd):
            if not command:
                continue
            argv = expand_command(command, context, recipe.targets)
            parts.append(" ".join(shlex.quote(arg) for arg in argv))
        script = " && ".join(parts)
        logger.info("build %s in container: %s", key, script)
        proc = container.run(
            recipe.image,
            script,
            workspace=workspace,
            workdir=container_build,
            env=build_env,
            docker_args=config.run.docker_args,
            extra_volumes=config.run.extra_volumes,
        )
        if proc.returncode != 0:
            raise BuildError(f"build {key} failed:\n{_tail(proc)}")
    else:
        backend = plugins.load("velo.builders", recipe.mode)
        backend.build(workspace=workspace, config=config, source=src, tree=tree)

    marker.write_text(
        json.dumps(
            {
                "key": key,
                "sha": sha,
                "repo": str(repo),
                "variant": variant.label,
                "flags": flags,
                "config": config.build_config_hash,
                "built_at": datetime.now(UTC).isoformat(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return BuildTree(
        key=key, sha=sha, src=src, tree=tree, variant=variant, repo=repo
    )
