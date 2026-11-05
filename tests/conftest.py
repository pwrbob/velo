"""Shared test fixtures: a throwaway project with its own git history."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

MANIFEST = """\
[project]
name = "demo"
source_repo = "."

[state]
dir = ".velo"

[build]
mode = "local"
build_cmd = ["cc", "-O2", "-o", "@BUILD@/bench", "@SRC@/bench.c"]

[run]
tokens = { THREADS = "{threads}" }

[metrics]
wall = { kind = "wall" }
cpu = { kind = "cpu" }
fast = { kind = "regex", regex = "checksum=([0-9]+)", unit = "ops" }

[policy]
regimes = ["small", "large"]
stage_of_record = { compute = "large" }
require_large_regime = true

[preflight]
require_quiet = false
forbidden_containers = []
"""

BENCH_C = """\
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    long workload = 100000;
    for (int i = 1; i + 1 < argc; i++) {
        if (strcmp(argv[i], "--workload") == 0) {
            workload = atol(argv[i + 1]);
        }
    }
    volatile unsigned long long state = 0;
    for (long i = 0; i < workload; i++) {
        state = state * 6364136223846793005ULL + 1442695040888963407ULL;
    }
    printf("checksum=%llu\\n", state);
    return 0;
}
"""

SUITE = """\
small = bench --workload 200000 | phase=compute regime=small
large = bench --workload 800000 | phase=compute regime=large
"""


def git(repo: Path, *args: str) -> str:
    """Run git in a test repository and return stdout."""
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def make_project(root: Path) -> Path:
    """Create a git-backed project with a C benchmark."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "velo.toml").write_text(MANIFEST, encoding="utf-8")
    (root / "suite.rc").write_text(SUITE, encoding="utf-8")
    (root / "bench.c").write_text(BENCH_C, encoding="utf-8")
    (root / ".gitignore").write_text(".velo/\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.email=dev@example.com",
        "-c",
        "user.name=dev",
        "commit",
        "-q",
        "-m",
        "initial",
    )
    return root


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A committed project under the test's temporary directory."""
    return make_project(tmp_path / "proj")
