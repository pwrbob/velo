"""Versioned input sets.

Inputs are registered per project and per set version. The content hash
is derived from the files that make up the input, so a changed input is
a different input.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from velo.store import Store


@dataclass(frozen=True)
class InputEntry:
    """One frozen input.

    Attributes:
        input_id: Stable id within the set version.
        payload: Arbitrary JSON-serializable metadata.
        artifact_hash: Hash of the input's files.
        params_ref: Optional parameter file reference.
    """

    input_id: str
    payload: dict[str, object]
    artifact_hash: str
    params_ref: str | None = None


def content_hash(paths: Iterable[Path]) -> str:
    """Hash a set of files by relative name and bytes."""
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def entry_from_directory(directory: Path) -> InputEntry:
    """Build an entry from a directory; ``meta.json`` is optional."""
    files = [path for path in directory.rglob("*") if path.is_file()]
    if not files:
        raise ValueError(f"input directory {directory} is empty")
    meta_path = directory / "meta.json"
    payload: dict[str, object] = {}
    if meta_path.is_file():
        decoded = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError(f"{meta_path} must contain an object")
        payload = decoded
        files = [path for path in files if path != meta_path]
    params = payload.get("params_ref")
    return InputEntry(
        input_id=directory.name,
        payload=payload,
        artifact_hash=content_hash(files),
        params_ref=str(params) if params is not None else None,
    )


def register_inputs(
    store: Store,
    *,
    project: str,
    version: str,
    entries: Iterable[InputEntry],
) -> int:
    """Register or update every entry of one input set version."""
    count = 0
    for entry in entries:
        store.upsert_input(
            project=project,
            version=version,
            input_id=entry.input_id,
            payload=entry.payload,
            artifact_hash=entry.artifact_hash,
            params_ref=entry.params_ref,
        )
        count += 1
    return count


def load_input_set(directory: Path) -> list[InputEntry]:
    """Load every input directory under a set directory."""
    if not directory.is_dir():
        raise ValueError(f"input set directory not found: {directory}")
    return [
        entry_from_directory(path)
        for path in sorted(directory.iterdir())
        if path.is_dir()
    ]
