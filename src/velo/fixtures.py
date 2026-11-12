"""Content-addressed prepared artifacts (fixtures).

A fixture is a command that produces an artifact shared by every
variant. Its key hashes the command and the contents of its declared
inputs, so an unchanged fixture is built once.

Spec grammar (one per line)::

    name = <command...> [| inputs=path1,path2]

The command must write its output to ``@OUT@``, which expands to the
fixture's content-addressed directory.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shlex
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from velo import container
from velo.build import BuildTree
from velo.config import Config
from velo.tokens import expand
from velo.workspace import Workspace

logger = logging.getLogger(__name__)


class FixtureError(RuntimeError):
    """Raised when a fixture cannot be built."""


@dataclass(frozen=True)
class FixtureSpec:
    """One fixture definition."""

    name: str
    command: tuple[str, ...]
    inputs: tuple[str, ...] = ()


def parse_fixtures_rc(text: str) -> list[FixtureSpec]:
    """Parse a fixtures file."""
    specs: list[FixtureSpec] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        command_text, pipe, tags = line.partition("|")
        name, sep, rest = command_text.partition("=")
        if not sep or not name.strip() or not rest.strip():
            raise FixtureError(f"line {lineno}: expected 'name = command'")
        inputs: tuple[str, ...] = ()
        if pipe:
            for token in tags.split():
                key, eq, value = token.partition("=")
                if not eq or key != "inputs":
                    raise FixtureError(f"line {lineno}: bad tag {token!r}")
                inputs = tuple(v for v in value.split(",") if v)
        specs.append(
            FixtureSpec(
                name=name.strip(),
                command=tuple(rest.split()),
                inputs=inputs,
            )
        )
    return specs


def spec_key(spec: FixtureSpec, source_root: Path) -> str:
    """Content key of a fixture spec."""
    digest = hashlib.sha256()
    digest.update(" ".join(spec.command).encode("utf-8"))
    for relative in spec.inputs:
        path = source_root / relative
        if not path.is_file():
            raise FixtureError(f"fixture {spec.name!r}: missing input {path}")
        digest.update(relative.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def ensure_fixture(
    workspace: Workspace,
    config: Config,
    tree: BuildTree,
    spec: FixtureSpec,
    *,
    threads: int = 1,
) -> Path:
    """Build a fixture if needed and return its directory.

    Raises:
        FixtureError: When the build command fails.
    """
    workspace.ensure()
    key = spec_key(spec, tree.src)
    out = workspace.fixtures_dir / key
    marker = out / ".built"
    if marker.is_file():
        return out
    out.mkdir(parents=True, exist_ok=True)
    recipe = config.recipe_for(tree.variant)
    build_env = {**recipe.env, **tree.variant.env}
    extra = {
        "OUT": str(out),
        "FLAGS": tree.variant.build_flags or config.build.flags,
    }
    if recipe.mode == "container":
        extra["OUT"] = f"/scratch/fixtures/{key}"
    args = [
        expand(
            token,
            threads=threads,
            src=(
                config.run.src_template.format(key=tree.key, sha=tree.sha)
                if recipe.mode == "container"
                else str(tree.src)
            ),
            build=(
                config.run.build_template.format(key=tree.key, sha=tree.sha)
                if recipe.mode == "container"
                else str(tree.tree)
            ),
            env=workspace.child_env(build_env),
            extra=extra,
        )
        for token in spec.command
    ]
    if recipe.mode == "container":
        if not config.run.image:
            raise FixtureError("[run].image is required in container mode")
        proc = container.run(
            config.run.image,
            " ".join(shlex.quote(arg) for arg in args),
            workspace=workspace,
            workdir=config.run.container_workdir,
            env=build_env,
            docker_args=config.run.docker_args,
            extra_volumes=config.run.extra_volumes,
        )
    else:
        try:
            proc = subprocess.run(
                args,
                cwd=workspace.root,
                env=workspace.child_env(build_env),
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            raise FixtureError(
                f"cannot run fixture {spec.name!r}: {exc}"
            ) from exc
    if proc.returncode != 0:
        tail = "\n".join(
            ((proc.stdout or "") + (proc.stderr or ""))
            .strip()
            .splitlines()[-15:]
        )
        raise FixtureError(f"fixture {spec.name!r} failed:\n{tail}")
    marker.write_text(
        json.dumps(
            {
                "name": spec.name,
                "key": key,
                "built_at": datetime.now(UTC).isoformat(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return out


def fixture_paths(
    specs: list[FixtureSpec],
    source_root: Path,
    workspace: Workspace,
) -> dict[str, str]:
    """Map fixture names to their host directories without building."""
    return {
        spec.name: str(workspace.fixtures_dir / spec_key(spec, source_root))
        for spec in specs
    }
