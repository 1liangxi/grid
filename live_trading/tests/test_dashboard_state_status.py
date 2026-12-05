"""The dashboard must not render an unknown state as a healthy one.

The audit's section 6.1: the page read a hard-coded `live_state.json` (so a
dry-run engine's page described a different file), degraded a missing or corrupt
file to `{}`, and then showed `LIVE` with the safety latch "normal" and a
timestamp as the only heartbeat signal. A screen that is reassuring precisely
when the process is dead is worse than no screen.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from live_trading.dashboard import PAGE, STALE_STATE_SECONDS, load_state_with_status


def write_state(path: Path, **fields) -> None:
    payload = {
        "dry_run": False,
        "heartbeat_utc": "2026-09-17T12:00:00+00:00",
        "account_safety_latched": False,
    }
    payload.update(fields)
    path.write_text(json.dumps(payload), encoding="utf-8")


class TestStateStatus:
    def test_a_missing_file_is_missing_not_empty(self, tmp_path):
        state, status = load_state_with_status(str(tmp_path / "live_state.json"))
        assert state == {}
        assert status["status"] == "MISSING"

    def test_a_corrupt_file_is_unreadable_with_a_reason(self, tmp_path):
        path = tmp_path / "live_state.json"
        path.write_text("{not json", encoding="utf-8")
        state, status = load_state_with_status(str(path))
        assert state == {}
        assert status["status"] == "UNREADABLE"
        assert "error" in status

    def test_a_non_object_state_is_unreadable(self, tmp_path):
        path = tmp_path / "live_state.json"
        path.write_text("[1, 2]", encoding="utf-8")
        assert load_state_with_status(str(path))[1]["status"] == "UNREADABLE"

    def test_a_fresh_heartbeat_is_ok_with_an_age(self, tmp_path):
        from datetime import datetime, timezone

        path = tmp_path / "live_state.json"
        write_state(
            path, heartbeat_utc=datetime.now(timezone.utc).isoformat()
        )
        state, status = load_state_with_status(str(path))
        assert status["status"] == "OK"
        assert status["age_seconds"] == pytest.approx(0.0, abs=30.0)
        assert state["dry_run"] is False

    def test_an_old_heartbeat_is_stale(self, tmp_path):
        from datetime import datetime, timedelta, timezone

        path = tmp_path / "live_state.json"
        write_state(
            path,
            heartbeat_utc=(
                datetime.now(timezone.utc) - timedelta(seconds=STALE_STATE_SECONDS + 60)
            ).isoformat(),
        )
        assert load_state_with_status(str(path))[1]["status"] == "STALE"

    def test_a_state_without_a_heartbeat_falls_back_to_the_file_mtime(self, tmp_path):
        path = tmp_path / "live_state.json"
        path.write_text(json.dumps({"dry_run": False}), encoding="utf-8")
        old = time.time() - (STALE_STATE_SECONDS + 120)
        os.utime(path, (old, old))
        _, status = load_state_with_status(str(path))
        assert status["status"] == "STALE"
        assert status["age_seconds"] > STALE_STATE_SECONDS

    def test_a_garbage_heartbeat_falls_back_to_the_mtime_too(self, tmp_path):
        path = tmp_path / "live_state.json"
        write_state(path, heartbeat_utc="not-a-timestamp")
        _, status = load_state_with_status(str(path))
        assert status["status"] == "OK", "the file was just written"
        assert status["age_seconds"] is not None


class TestPageHonesty:
    def test_the_page_reads_the_status_block(self):
        assert "state_status" in PAGE
        assert "ss.status==='OK'" in PAGE

    def test_the_page_says_unknown_rather_than_live_when_the_mode_is_missing(self):
        assert "return['未知','bad']" in PAGE

    def test_the_page_marks_stale_data_instead_of_showing_positions(self):
        assert "STALE/UNKNOWN" in PAGE

    def test_the_page_does_not_call_a_missing_state_normal(self):
        assert "(fresh?'正常':'未知')" in PAGE
