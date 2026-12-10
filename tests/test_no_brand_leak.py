"""Guard: the project never names private hosts, accounts, or targets.

A personal domain, a home directory, or a private remote would tie every
run to one machine and one person. The checks below work on shapes, so
nothing private has to be written into this file for the rule to hold.

Anyone who wants an exact-name check as well can keep those names on
their own machine: one per line in ``BRAND_WORDS``, or in the gitignored
``tests/.brand-words``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

EXCLUDED_DIRS = {
    ".git",
    ".velo",
    ".crush",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
}

WORDS_ENV = "BRAND_WORDS"
WORDS_FILE = REPO_ROOT / "tests" / ".brand-words"

# Reserved for documentation and tests, so a fixture can stay fake.
ALLOWED_HOSTS = ("example.com", "example.net", "example.org", "localhost")

# A mail address on a real domain, a home or runtime directory owned by a
# person rather than a build, and a repository fetched from a machine
# named in front of the colon. A sandbox keeps its scratch under a
# directory named after the role, so the lookbehinds leave it alone.
FORBIDDEN_PATTERNS = [
    re.compile(
        r"[\w.+-]+@(?!(?:example\.(?:com|net|org)|localhost)\W)"
        r"[\w-]+\.[A-Za-z]{2,}"
    ),
    re.compile(r"(?<![\w/])/(?:home|Users|run/user)/[\w.-]+/"),
    re.compile(r"(?<![\w/])[a-z][a-z0-9-]{2,}:git/"),
]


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


def _forbidden_words() -> list[str]:
    """Names kept on one machine, which is why they are not stored here."""
    text = os.environ.get(WORDS_ENV, "")
    if WORDS_FILE.is_file():
        text += "\n" + WORDS_FILE.read_text(encoding="utf-8")
    return [word for word in text.lower().replace(",", " ").split() if word]


def _violations(text: str) -> list[str]:
    """Return what `text` leaks: a forbidden name, or one of the shapes."""
    lowered = text.lower()
    found = [word for word in _forbidden_words() if word in lowered]
    found += [
        pattern.pattern
        for pattern in FORBIDDEN_PATTERNS
        if pattern.search(text) is not None
    ]
    return found


def test_no_private_names() -> None:
    problems: list[str] = []
    for path in _text_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found = _violations(text)
        if found:
            rel = path.relative_to(REPO_ROOT)
            problems.append(f"{rel}: {', '.join(found)}")
    assert not problems, "\n".join(problems)


def test_bicycle_assets_exist() -> None:
    assert (REPO_ROOT / "assets" / "velo-ascii.txt").is_file()
