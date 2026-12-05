"""F11: `errors: 0` in a report must not mean "no phase failed".

`engine.low_freq_tick()` catches failures in the decision, monitor, grid
reconcile, protection and risk phases, logs them and carries on. The replay
report's `errors` field counted only what reached its own event stream, so a run
whose grid reconcile raised on every tick -- or whose strategy leg was silently
refused all window -- could still print `errors 0`. The audit's N probe: a risk
phase that raises a RuntimeError leaves the tick returning normally with the
safety latch false and the error only in the logger.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from live_trading.logger import StructuredLogger


class TestErrorFunnel:
    def test_logging_an_error_event_is_counted_by_phase(self, tmp_path):
        logger = StructuredLogger(str(tmp_path / "events.jsonl"))
        logger.event("error", phase="reconcile_grid", error="RuntimeError: boom")
        logger.event("error", phase="reconcile_grid", error="RuntimeError: boom again")
        logger.event("error", phase="monitor", error="SodexApiError: offline")
        logger.event("grid_stop", coin="ETH", reason="disaster_stop")

        assert logger.error_count == 3, "non-error events are not errors"
        assert logger.error_counts == {"reconcile_grid": 2, "monitor": 1}

    def test_an_error_without_a_phase_falls_back_to_the_event_name(self, tmp_path):
        logger = StructuredLogger(str(tmp_path / "events.jsonl"))
        logger.event("error", error="something")
        assert logger.error_counts == {"error": 1}

    def test_the_counter_survives_rotation(self, tmp_path):
        logger = StructuredLogger(str(tmp_path / "events.jsonl"), max_bytes=200, backup_count=1)
        for index in range(50):
            logger.event("error", phase="monitor", error=f"boom {index}", padding="x" * 40)
        assert logger.error_count == 50, "rotation must not reset the count"
        assert (tmp_path / "events.jsonl.1").exists()


class TestReportCarriesThem:
    def test_the_replay_report_field_is_present_even_when_empty(self):
        """A missing field is indistinguishable from a field nobody added."""
        source = Path("live_trading/replay_engine.py").read_text(encoding="utf-8")
        assert '"internal_errors"' in source
        assert '"internal_error_count"' in source

    def test_the_engine_records_a_phase_failure_instead_of_only_surviving_it(self, tmp_path):
        """The audit's N probe: a phase raises, the tick still returns, and the
        failure is counted -- not merely written to a log nobody aggregates."""
        from datetime import datetime, timezone

        from live_trading.engine import LiveEngine

        engine = LiveEngine.__new__(LiveEngine)
        engine.dry_run = True
        engine.persist_state = False
        engine.logger = StructuredLogger(str(tmp_path / "events.jsonl"))
        engine.notifier = type(
            "N", (), {"error": staticmethod(lambda *a, **k: None), "event": staticmethod(lambda *a, **k: None)}
        )()
        engine.last_monitor = {}
        engine.grid_leg = None
        engine.trend_leg = None
        engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
        engine.trend_signal_cache = {}
        engine.pending_decisions = {}
        engine.last_eval_utc = datetime.now(timezone.utc)

        def explode():
            raise RuntimeError("evaluate failed")

        engine._evaluate_due_events = explode
        engine._monitor_once = lambda: {"ok": False}
        engine._expire_stale_grid_signals = lambda: None
        engine._deployable_grid_signals = lambda: {}

        result = engine.low_freq_tick()

        assert result["ts_utc"], "the tick still returns"
        assert engine.logger.error_counts.get("evaluate_due_events") == 1
        assert engine.logger.error_count == 1
