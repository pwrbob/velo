"""Guard: the project never names other codebases or products."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

EXCLUDED_DIRS = {
    ".git",
    ".velo",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
}

# Built at runtime so this file does not itself contain the literals.
FORBIDDEN_WORDS = [
    "target" + "target" + "target",
    "target" + "target" + "target",
    "target" + "target" + "target",
    "target" + "target",
    "target" + "target",
]
FORBIDDEN_PATTERNS = [re.compile("target" + "target" + "target", re.IGNORECASE)]


def _text_files() -> list[Path]:
    files: list[Path] = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(
            part in EXCLUDED_DIRS for part in path.relative_to(REPO_ROOT).parts
        ):
            continue
        files.append(path)
    return files


def test_no_forbidden_names() -> None:
    problems: list[str] = []
    for path in _text_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        lowered = text.lower()
        for word in FORBIDDEN_WORDS:
            if word in lowered:
                problems.append(f"{path.relative_to(REPO_ROOT)}: {word!r}")
        for pattern in FORBIDDEN_PATTERNS:
            if pattern.search(text):
                problems.append(
                    f"{path.relative_to(REPO_ROOT)}: {pattern.pattern!r}"
                )
    assert not problems, "\n".join(problems)


def test_bicycle_assets_exist() -> None:
    assert (REPO_ROOT / "assets" / "velo-ascii.txt").is_file()
