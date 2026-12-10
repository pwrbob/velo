"""Guard: the project never names private hosts, accounts, or targets.

A personal domain, a home directory, or a private remote would tie every
run to one machine and one person. The shape checks below need no private
name written down, so they run everywhere.

The exact-name check (other projects, products, harnesses) needs a word
list, which is kept on one machine on purpose: one name per line in
``BRAND_WORDS``, or in the gitignored ``tests/.brand-words``. Without a
list that test is reported as skipped, never as passed.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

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

_ALLOWED = "|".join(re.escape(host) for host in ALLOWED_HOSTS)

# A mail address on a real domain, a home or runtime directory owned by a
# person rather than a build, and a repository fetched from a machine
# named in front of the colon. An allowed host may carry subdomains and
# may end the text or a sentence, but not continue into another domain.
# A sandbox keeps its scratch under a directory named after the role, so
# the lookbehinds leave it alone.
FORBIDDEN_PATTERNS = [
    re.compile(
        r"[\w.+-]+@"
        rf"(?!(?:[\w-]+\.)*(?:{_ALLOWED})(?![\w-]|\.\w))"
        r"[\w-]+\.[A-Za-z]{2,}",
        re.IGNORECASE,
    ),
    re.compile(r"(?<![\w/])/(?:home|Users|run/user)/[\w.-]+/"),
    re.compile(r"(?<![\w/])[a-z][a-z0-9-]{2,}:git/"),
]


def _text_files() -> list[Path]:
    files: list[Path] = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file() or path == WORDS_FILE:
            continue
        if any(
            part in EXCLUDED_DIRS for part in path.relative_to(REPO_ROOT).parts
        ):
            continue
        files.append(path)
    return files


def _texts() -> list[tuple[Path, str]]:
    texts: list[tuple[Path, str]] = []
    for path in _text_files():
        try:
            texts.append((path, path.read_text(encoding="utf-8")))
        except (UnicodeDecodeError, OSError):
            continue
    return texts


def _forbidden_words() -> list[str]:
    """Names kept on one machine, which is why they are not stored here."""
    text = os.environ.get(WORDS_ENV, "")
    if WORDS_FILE.is_file():
        text += "\n" + WORDS_FILE.read_text(encoding="utf-8")
    return [word for word in text.lower().replace(",", " ").split() if word]


def _shape_violations(text: str) -> list[str]:
    """Return the patterns of the private shapes that `text` contains."""
    return [
        pattern.pattern
        for pattern in FORBIDDEN_PATTERNS
        if pattern.search(text) is not None
    ]


def _report(problems: list[str]) -> None:
    assert not problems, "\n".join(problems)


def test_no_private_shapes() -> None:
    problems: list[str] = []
    for path, text in _texts():
        found = _shape_violations(text)
        if found:
            rel = path.relative_to(REPO_ROOT)
            problems.append(f"{rel}: {', '.join(found)}")
    _report(problems)


def test_no_listed_names() -> None:
    words = _forbidden_words()
    if not words:
        pytest.skip(
            f"no word list: set {WORDS_ENV} or create "
            f"{WORDS_FILE.relative_to(REPO_ROOT)}"
        )
    problems: list[str] = []
    for path, text in _texts():
        lowered = text.lower()
        found = [word for word in words if word in lowered]
        if found:
            rel = path.relative_to(REPO_ROOT)
            problems.append(f"{rel}: {', '.join(found)}")
    _report(problems)


def test_words_file_is_not_scanned() -> None:
    assert WORDS_FILE not in _text_files()


# Built at runtime so this file holds no address the scan would flag.
AT = "@"


@pytest.mark.parametrize(
    "text",
    [
        f"contact: user{AT}example.com",
        f"user{AT}example.org.",
        f"a{AT}Example.COM",
        f"ci{AT}mail.example.org",
        f"x{AT}EXAMPLE.NET and more",
    ],
)
def test_reserved_addresses_are_allowed(text: str) -> None:
    assert _shape_violations(text) == []


@pytest.mark.parametrize(
    "text",
    [
        f"user{AT}mail.invalid-host.io",
        f"user{AT}example.com.attacker.io",
        f"user{AT}notexample.com",
        f"user{AT}Example.co",
    ],
)
def test_real_addresses_are_flagged(text: str) -> None:
    assert _shape_violations(text) != []


def test_bicycle_assets_exist() -> None:
    assert (REPO_ROOT / "assets" / "velo-ascii.txt").is_file()
