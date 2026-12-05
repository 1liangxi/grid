"""Ledger persistence tests: events + session history survive reload."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from analysis import events as analysis_events  # noqa: E402
from weekend_grid_bot import bot as botmod  # noqa: E402
from weekend_grid_bot.config import Config  # noqa: E402
from weekend_grid_bot.event_store import (  # noqa: E402
    EVENT_DB_SCHEMA_VERSION,
    EventStoreSchemaError,
    connect_event_db,
)
from weekend_grid_bot.ledger import EventsLog, SessionLedger  # noqa: E402


def test_events_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "events.jsonl"
        log = EventsLog(path)
        log.append("deploy", anchor=63000, buys=10)
        log.append("fills", count=2, detail=[{"side": "buy", "price": 62900}])
        reloaded = EventsLog(path)
        recent = reloaded.recent()
        assert len(recent) == 2
        assert recent[0]["kind"] == "deploy"
        assert recent[0]["anchor"] == 63000
        assert recent[1]["count"] == 2


def test_events_db_path_is_never_inferred_from_directory_names(tmp_path: Path):
    data_dir = tmp_path / "weekend_grid_bot" / "data"
    path = data_dir / "events.jsonl"
    log = EventsLog(path)

    log.append("deploy", anchor=63000)

    assert log.db_path is None
    assert not (data_dir / "events.db").exists()


def test_events_explicit_db_path_roundtrip(tmp_path: Path):
    path = tmp_path / "custom-data" / "events.jsonl"
    db_path = tmp_path / "custom-data" / "events.db"
    log = EventsLog(path, db_path=db_path)

    log.append("deploy", anchor=63000)

    assert log.db_path == db_path
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT kind, payload FROM events").fetchone()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        meta_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta_events'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0] == "deploy"
    assert '"anchor": 63000' in row[1]
    assert version == EVENT_DB_SCHEMA_VERSION
    assert meta_exists is not None


def test_event_db_upgrades_legacy_unversioned_schema(tmp_path: Path):
    db_path = tmp_path / "legacy-events.db"
    raw = sqlite3.connect(db_path)
    try:
        raw.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(ts, kind, payload))"
        )
        raw.execute(
            "INSERT INTO events (ts, kind, payload) VALUES (?,?,?)",
            ("2026-09-12T00:00:00+00:00", "deploy", '{"kind":"deploy"}'),
        )
        raw.commit()
    finally:
        raw.close()

    conn = connect_event_db(db_path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        meta_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta_events'"
        ).fetchone()
    finally:
        conn.close()

    assert version == EVENT_DB_SCHEMA_VERSION
    assert count == 1
    assert meta_exists is not None


def test_event_db_rejects_unknown_newer_schema_without_mutation(tmp_path: Path):
    db_path = tmp_path / "future-events.db"
    raw = sqlite3.connect(db_path)
    try:
        raw.execute("PRAGMA user_version = 99")
        raw.commit()
    finally:
        raw.close()

    with pytest.raises(EventStoreSchemaError, match="unsupported event DB schema version 99"):
        connect_event_db(db_path)

    raw = sqlite3.connect(db_path)
    try:
        version = raw.execute("PRAGMA user_version").fetchone()[0]
        events_exists = raw.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
        ).fetchone()
    finally:
        raw.close()

    assert version == 99
    assert events_exists is None


def test_analysis_event_store_uses_shared_schema(monkeypatch, tmp_path: Path):
    db_path = tmp_path / "analysis-events.db"
    events_path = tmp_path / "analysis-events.jsonl"
    monkeypatch.setattr(analysis_events, "DB_PATH", str(db_path))
    monkeypatch.setattr(analysis_events, "EVENTS_JSONL", str(events_path))

    result = analysis_events.fetch_events()

    assert result["total"] == 0
    conn = sqlite3.connect(db_path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('events','meta_events')"
            )
        }
    finally:
        conn.close()
    assert version == EVENT_DB_SCHEMA_VERSION
    assert tables == {"events", "meta_events"}


def test_weekend_bot_wires_event_db_to_configured_data_dir(monkeypatch, tmp_path: Path):
    class FakeClient:
        def __init__(self, cfg: Config):
            self.cfg = cfg

    monkeypatch.setattr(botmod, "SodexClient", FakeClient)
    cfg = Config(data_dir=tmp_path / "custom-runtime")

    bot = botmod.WeekendGridBot(cfg)

    assert bot.events.path == cfg.data_dir / "events.jsonl"
    assert bot.events.db_path == cfg.data_dir / "events.db"


def test_session_ledger_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sessions.jsonl"
        ledger = SessionLedger(path)
        ledger.add({"session_key": "20260803-0000", "pnl": 1.23, "completed_rungs": 2})
        all_records = SessionLedger(path).all()
        assert len(all_records) == 1
        assert all_records[0]["pnl"] == 1.23


if __name__ == "__main__":
    test_events_roundtrip()
    test_session_ledger_roundtrip()
    print("test_ledger OK")
