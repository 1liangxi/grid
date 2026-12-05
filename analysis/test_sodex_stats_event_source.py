from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from analysis import events, sodex_stats


def _write_market_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, kind TEXT, payload TEXT)"
        )
        payload = json.dumps(
            {
                "ts": "2020-01-01T00:00:00+00:00",
                "kind": "deploy",
                "anchor": 999,
                "lower": 900,
                "upper": 1100,
                "buys": 99,
            }
        )
        conn.execute(
            "INSERT INTO events(ts, kind, payload) VALUES (?,?,?)",
            ("2020-01-01T00:00:00+00:00", "deploy", payload),
        )
        conn.commit()
    finally:
        conn.close()


def _write_runtime_jsonl(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "ts": "2026-09-01T08:00:00+08:00",
            "kind": "deploy",
            "anchor": 100_000,
            "lower": 95_000,
            "upper": 105_000,
            "buys": 10,
            "sells": 9,
        },
        {
            "ts": "2026-09-01T09:00:00+08:00",
            "kind": "fills",
            "count": 2,
            "detail": [
                {"side": "buy", "price": 99_000},
                {"side": "sell", "price": 100_000},
            ],
        },
        {
            "ts": "2026-09-01T10:00:00+08:00",
            "kind": "session_end",
        },
    ]
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def test_dashboard_event_stats_use_runtime_ledger_not_market_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    market_db = tmp_path / "data" / "market.db"
    runtime_db = tmp_path / "weekend_grid_bot" / "data" / "events.db"
    runtime_jsonl = tmp_path / "weekend_grid_bot" / "data" / "events.jsonl"
    _write_market_db(market_db)
    _write_runtime_jsonl(runtime_jsonl)

    monkeypatch.setattr(sodex_stats, "ROOT", str(tmp_path))
    monkeypatch.setattr(events, "DB_PATH", str(runtime_db))
    monkeypatch.setattr(events, "EVENTS_JSONL", str(runtime_jsonl))

    sessions = sodex_stats._events_sessions()
    since_ms = sodex_stats._events_since_ms()

    assert len(sessions) == 1
    assert sessions[0]["anchor"] == 100_000
    assert sessions[0]["fills"] == 2
    assert sessions[0]["round_trips"] == 1
    assert sessions[0]["end"] == "2026-09-01T10:00:00+08:00"
    assert since_ms == int(datetime.fromisoformat("2026-09-01T08:00:00+08:00").timestamp() * 1000)
    assert runtime_db.exists()


def test_event_store_reader_is_query_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime_db = tmp_path / "weekend_grid_bot" / "data" / "events.db"
    runtime_jsonl = tmp_path / "weekend_grid_bot" / "data" / "events.jsonl"
    _write_runtime_jsonl(runtime_jsonl)
    monkeypatch.setattr(events, "DB_PATH", str(runtime_db))
    monkeypatch.setattr(events, "EVENTS_JSONL", str(runtime_jsonl))

    conn = sodex_stats._open_event_store_readonly()
    assert conn is not None
    try:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute(
                "INSERT INTO events(ts, kind, payload) VALUES (?,?,?)",
                ("2099-01-01T00:00:00+00:00", "deploy", "{}"),
            )
    finally:
        conn.close()


def test_missing_runtime_event_store_returns_empty_without_falling_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    market_db = tmp_path / "data" / "market.db"
    _write_market_db(market_db)
    monkeypatch.setattr(sodex_stats, "ROOT", str(tmp_path))
    monkeypatch.setattr(events, "DB_PATH", str(tmp_path / "missing" / "events.db"))
    monkeypatch.setattr(events, "EVENTS_JSONL", str(tmp_path / "missing" / "events.jsonl"))

    assert sodex_stats._events_sessions() == []
    assert sodex_stats._events_since_ms() is None
