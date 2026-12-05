"""Shared SQLite schema for the weekend-grid event mirror and analysis UI."""

from __future__ import annotations

import sqlite3
from pathlib import Path


EVENT_DB_SCHEMA_VERSION = 1

EVENT_DB_DDL = """
CREATE TABLE IF NOT EXISTS events (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  ts      TEXT NOT NULL,
  kind    TEXT NOT NULL,
  payload TEXT NOT NULL,
  UNIQUE(ts, kind, payload)
);
CREATE TABLE IF NOT EXISTS meta_events (
  path   TEXT PRIMARY KEY,
  offset INTEGER
);
"""


class EventStoreSchemaError(RuntimeError):
    """Raised when an event DB uses a schema newer/unknown to this checkout."""


def ensure_event_db_schema(conn: sqlite3.Connection) -> int:
    """Create/upgrade the known event DB schema and return its version.

    Version 0 is the legacy unversioned layout.  It is upgraded in place with
    idempotent CREATE TABLE statements, then stamped as version 1.  Any other
    non-current version is rejected before DDL runs so an older checkout never
    mutates an unknown newer schema.
    """

    row = conn.execute("PRAGMA user_version").fetchone()
    version = int(row[0]) if row else 0
    if version not in (0, EVENT_DB_SCHEMA_VERSION):
        raise EventStoreSchemaError(
            f"unsupported event DB schema version {version}; expected {EVENT_DB_SCHEMA_VERSION}"
        )

    conn.executescript(EVENT_DB_DDL)
    if version == 0:
        conn.execute(f"PRAGMA user_version = {EVENT_DB_SCHEMA_VERSION}")
    conn.commit()
    return EVENT_DB_SCHEMA_VERSION


def connect_event_db(path: str | Path) -> sqlite3.Connection:
    """Open an event DB only after validating/upgrading its schema."""

    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        ensure_event_db_schema(conn)
    except Exception:
        conn.close()
        raise
    return conn
