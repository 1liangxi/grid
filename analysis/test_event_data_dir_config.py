from __future__ import annotations

import json
from pathlib import Path

from analysis import events, sodex_stats
from weekend_grid_bot.config import Config


def test_analysis_event_store_uses_config_data_dir(tmp_path, monkeypatch) -> None:
    runtime_dir = tmp_path / "runtime-ledger"
    runtime_dir.mkdir(parents=True)
    jsonl = runtime_dir / "events.jsonl"
    jsonl.write_text(
        json.dumps(
            {
                "ts": "2026-09-12T08:00:00+08:00",
                "kind": "deploy",
                "anchor": 100_000,
                "lower": 95_000,
                "upper": 105_000,
                "buys": 10,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(events, "load_config", lambda: Config(data_dir=runtime_dir))

    db_path, jsonl_path = events.event_store_paths()
    assert db_path == runtime_dir / "events.db"
    assert jsonl_path == jsonl

    assert events.ensure_imported() == 1
    assert db_path.exists()
    assert sodex_stats._events_sessions()[0]["anchor"] == 100_000


def test_explicit_event_path_monkeypatch_remains_supported(tmp_path, monkeypatch) -> None:
    runtime_db = tmp_path / "explicit" / "events.db"
    runtime_jsonl = tmp_path / "explicit" / "events.jsonl"
    monkeypatch.setattr(events, "DB_PATH", str(runtime_db))
    monkeypatch.setattr(events, "EVENTS_JSONL", str(runtime_jsonl))
    monkeypatch.setattr(
        events,
        "load_config",
        lambda: (_ for _ in ()).throw(AssertionError("explicit paths should win")),
    )

    db_path, jsonl_path = events.event_store_paths()

    assert db_path == runtime_db
    assert jsonl_path == runtime_jsonl
