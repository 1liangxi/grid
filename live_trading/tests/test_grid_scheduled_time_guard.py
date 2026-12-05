from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from live_trading.engine import LiveEngine


def _engine(now: datetime | None = None) -> LiveEngine:
    engine = LiveEngine.__new__(LiveEngine)
    current = now or datetime(2026, 9, 12, 0, 0, tzinfo=timezone.utc)
    engine.config = SimpleNamespace(raw={})
    engine._now = lambda: current
    return engine


def test_missing_scheduled_time_remains_valid_for_adhoc_signal() -> None:
    engine = _engine()

    assert engine._grid_signal_is_fresh({"deploy": True}) is True


def test_malformed_nonempty_scheduled_time_fails_closed() -> None:
    engine = _engine()

    assert engine._grid_signal_is_fresh(
        {"deploy": True, "scheduled_utc": "not-an-iso-timestamp"}
    ) is False


def test_valid_recent_scheduled_time_is_fresh() -> None:
    now = datetime(2026, 9, 12, 0, 0, tzinfo=timezone.utc)
    engine = _engine(now)

    assert engine._grid_signal_is_fresh(
        {"deploy": True, "scheduled_utc": (now - timedelta(minutes=30)).isoformat()}
    ) is True


def test_start_grid_blocks_malformed_scheduled_signal_before_exchange_access() -> None:
    engine = _engine()
    events: list[tuple[str, dict]] = []
    engine.grid_leg = None
    engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
    engine.logger = SimpleNamespace(
        event=lambda kind, **payload: events.append((kind, payload))
    )

    engine._start_grid(
        "BTC", {"deploy": True, "scheduled_utc": "definitely-not-a-time"}
    )

    assert engine.grid_leg is None
    assert engine.grid_signal_cache["BTC"]["deploy"] is False
    assert engine.grid_signal_cache["BTC"]["reason"] == "stale_grid_signal"
    assert events and events[-1][0] == "grid_skip"


def test_grid_session_end_uses_guarded_valid_schedule() -> None:
    engine = _engine()
    scheduled = datetime(2026, 9, 12, 8, 30, tzinfo=timezone.utc)

    assert engine._grid_session_end(
        "BTC", {"scheduled_utc": scheduled.isoformat()}
    ) == scheduled + timedelta(days=7)
    assert engine._grid_session_end(
        "ETH", {"scheduled_utc": scheduled.isoformat()}
    ) == scheduled + timedelta(days=3)


def test_grid_session_end_malformed_schedule_does_not_raise() -> None:
    engine = _engine()
    started = datetime(2026, 9, 12, 0, 0, tzinfo=timezone.utc)

    malformed = engine._grid_session_end(
        "BTC", {"scheduled_utc": "not-an-iso-timestamp"}, started_at=started
    )
    missing = engine._grid_session_end("BTC", {}, started_at=started)

    assert malformed == missing
