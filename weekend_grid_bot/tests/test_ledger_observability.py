"""Persistence failures must be visible without changing ledger control flow."""

from __future__ import annotations

import logging
from pathlib import Path

from weekend_grid_bot.ledger import EventsLog, SessionLedger


def _fail_target_open(monkeypatch, target: Path, message: str = "disk full") -> None:
    original = Path.open

    def patched(path: Path, *args, **kwargs):
        if path == target:
            raise OSError(message)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", patched)


def _fail_target_read_text(monkeypatch, target: Path, message: str = "read failed") -> None:
    original = Path.read_text

    def patched(path: Path, *args, **kwargs):
        if path == target:
            raise OSError(message)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", patched)


def test_event_jsonl_write_failure_is_logged(monkeypatch, caplog, tmp_path: Path):
    path = tmp_path / "events.jsonl"
    log = EventsLog(path)
    _fail_target_open(monkeypatch, path)

    with caplog.at_level(logging.ERROR, logger="weekend_grid_bot.ledger"):
        log.append("deploy", anchor=63000)

    assert "event JSONL write failed" in caplog.text
    assert str(path) in caplog.text
    assert "disk full" in caplog.text


def test_session_ledger_write_failure_is_logged(monkeypatch, caplog, tmp_path: Path):
    path = tmp_path / "sessions.jsonl"
    ledger = SessionLedger(path)
    _fail_target_open(monkeypatch, path)

    with caplog.at_level(logging.ERROR, logger="weekend_grid_bot.ledger"):
        ledger.add({"session_key": "20260912-0000"})

    assert "session ledger write failed" in caplog.text
    assert str(path) in caplog.text
    assert "disk full" in caplog.text


def test_event_jsonl_load_failure_is_logged(monkeypatch, caplog, tmp_path: Path):
    path = tmp_path / "events.jsonl"
    path.write_text('{"kind":"deploy"}\n', encoding="utf-8")
    _fail_target_read_text(monkeypatch, path)

    with caplog.at_level(logging.WARNING, logger="weekend_grid_bot.ledger"):
        log = EventsLog(path)

    assert log.recent() == []
    assert "event JSONL load failed" in caplog.text
    assert str(path) in caplog.text
    assert "read failed" in caplog.text


def test_session_ledger_load_failure_is_logged(monkeypatch, caplog, tmp_path: Path):
    path = tmp_path / "sessions.jsonl"
    path.write_text('{"session_key":"20260912-0000"}\n', encoding="utf-8")
    _fail_target_read_text(monkeypatch, path)

    with caplog.at_level(logging.WARNING, logger="weekend_grid_bot.ledger"):
        rows = SessionLedger(path).all()

    assert rows == []
    assert "session ledger load failed" in caplog.text
    assert str(path) in caplog.text
    assert "read failed" in caplog.text
