from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from live_trading import state


UTC = timezone.utc


def _empty_engine() -> SimpleNamespace:
    return SimpleNamespace(
        grid_leg=None,
        trend_leg=None,
        grid_signal_cache={},
        trend_signal_cache={},
        last_trend_stop_utc={},
        last_grid_stop={},
        pending_decisions={},
        last_eval_utc=datetime(2026, 9, 12, tzinfo=UTC),
        last_monitor={},
        account_safety_latched=False,
        account_safety_reason="",
        pending_trend_entry=None,
    )


def test_save_state_fsyncs_file_before_replace_and_directory_after(tmp_path, monkeypatch) -> None:
    target = tmp_path / "nested" / "live_state.json"
    events: list[str] = []
    real_fsync = state.os.fsync
    real_replace = state.os.replace

    def recording_fsync(fd: int) -> None:
        events.append("fsync")
        real_fsync(fd)

    def recording_replace(src, dst) -> None:
        events.append("replace")
        real_replace(src, dst)

    monkeypatch.setattr(state.os, "fsync", recording_fsync)
    monkeypatch.setattr(state.os, "replace", recording_replace)

    state.save_state(_empty_engine(), str(target))

    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["last_eval_utc"] == "2026-09-12T00:00:00+00:00"
    replace_index = events.index("replace")
    assert "fsync" in events[:replace_index]
    if os.name != "nt":
        assert "fsync" in events[replace_index + 1 :]
    assert not target.with_name(target.name + ".tmp").exists()


def test_atomic_write_preserves_old_target_and_cleans_temp_on_replace_failure(
    tmp_path, monkeypatch
) -> None:
    target = tmp_path / "live_state.json"
    target.write_text('{"version":"old"}', encoding="utf-8")

    def fail_replace(_src, _dst) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(state.os, "replace", fail_replace)

    with pytest.raises(OSError, match="replace failed"):
        state._atomic_write_json(target, {"version": "new"})

    assert target.read_text(encoding="utf-8") == '{"version":"old"}'
    assert not target.with_name(target.name + ".tmp").exists()


def test_clear_safety_latch_uses_durable_atomic_writer(tmp_path, monkeypatch) -> None:
    target = tmp_path / "live_state.json"
    target.write_text(
        json.dumps(
            {
                "grid_leg": None,
                "trend_leg": None,
                "account_safety_latched": True,
                "account_safety_reason": "manual_test",
            }
        ),
        encoding="utf-8",
    )
    execution = SimpleNamespace(
        get_positions=lambda: {},
        get_open_orders=lambda: {},
    )
    original = state._atomic_write_json
    calls: list[tuple[object, dict]] = []

    def recording_atomic_write(path, payload) -> None:
        calls.append((path, dict(payload)))
        original(path, payload)

    monkeypatch.setattr(state, "_atomic_write_json", recording_atomic_write)

    ok, reason = state.clear_account_safety_latch_if_clean(execution, str(target))

    assert ok is True
    assert reason == "cleared_after_clean_exchange_check"
    assert len(calls) == 1
    assert calls[0][1]["account_safety_latched"] is False
    assert json.loads(target.read_text(encoding="utf-8"))["account_safety_latched"] is False
