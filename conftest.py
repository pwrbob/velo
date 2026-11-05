"""Ensure the in-repo pytest base temp directory exists."""

from pathlib import Path


def pytest_configure(config: object) -> None:
    del config
    (Path(__file__).resolve().parent / ".velo" / "tmp").mkdir(
        parents=True, exist_ok=True
    )
