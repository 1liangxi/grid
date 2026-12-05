"""Persistent records: event stream + session history (JSONL files)."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from .event_store import connect_event_db


log = logging.getLogger("weekend_grid_bot.ledger")


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class EventsLog:
    """Append-only event stream (survives restarts)."""

    def __init__(self, path: Path, max_lines: int = 500, db_path: Path | None = None):
        self.path = path
        self.max_lines = max_lines
        self._recent: list[dict[str, Any]] = []
        self.db_path: Path | None = Path(db_path) if db_path is not None else None
        if path.exists():
            try:
                for line in path.read_text(encoding="utf-8").splitlines()[-max_lines:]:
                    self._recent.append(json.loads(line))
            except (json.JSONDecodeError, OSError) as exc:
                log.warning("event JSONL load failed path=%s: %s", self.path, exc)
                self._recent = []

    def append(self, kind: str, **fields: Any) -> None:
        row = {"ts": _now_iso(), "kind": kind, **fields}
        self._recent.append(row)
        self._recent = self._recent[-self.max_lines :]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as exc:
            log.error("event JSONL write failed path=%s: %s", self.path, exc)
        try:
            if self.db_path is not None:
                conn = connect_event_db(self.db_path)
                try:
                    conn.execute(
                        "INSERT OR IGNORE INTO events (ts, kind, payload) VALUES (?,?,?)",
                        (row["ts"], row["kind"], json.dumps(row, ensure_ascii=False)),
                    )
                    conn.commit()
                finally:
                    conn.close()
        except Exception as exc:  # noqa: BLE001 - JSONL remains the primary event record
            log.warning("event SQLite mirror write failed: %s", exc)

    def recent(self, n: int = 20) -> list[dict[str, Any]]:
        return self._recent[-n:]


class SessionLedger:
    """Append-only session results (survives restarts)."""

    def __init__(self, path: Path):
        self.path = path

    def add(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            log.error("session ledger write failed path=%s: %s", self.path, exc)

    def all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                out.append(json.loads(line))
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("session ledger load failed path=%s: %s", self.path, exc)
            return []
        return out
