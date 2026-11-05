"""Schema bootstrap and migration for the SQLite store."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1
SCHEMA_FILE = Path(__file__).with_name("schema.sql")
MIGRATIONS_DIR = Path(__file__).with_name("migrations")


def _version(conn: sqlite3.Connection) -> int:
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def migrate(conn: sqlite3.Connection) -> None:
    """Apply pending schema migrations.

    The base schema is applied as version 1. Later files in
    ``migrations/`` are applied in lexical order and are expected to be
    named ``NNNN_description.sql`` where NNNN is the resulting version.

    Args:
        conn: Open connection.
    """
    current = _version(conn)
    if current < 1:
        conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
        current = SCHEMA_VERSION
    if not MIGRATIONS_DIR.is_dir():
        return
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        try:
            version = int(path.name.split("_", 1)[0])
        except ValueError as exc:
            raise RuntimeError(f"bad migration name {path.name}") from exc
        if version <= current:
            continue
        conn.executescript(path.read_text(encoding="utf-8"))
        conn.execute(f"PRAGMA user_version = {version}")
        conn.commit()
        current = version
