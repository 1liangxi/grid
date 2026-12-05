from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from live_trading.engine import LiveEngine, TrendLeg
from live_trading.execution_semantics import SIDE_BUY


def test_live_trend_risk_revalidates_native_stop_each_tick() -> None:
    engine = LiveEngine.__new__(LiveEngine)
    engine.trend_leg = TrendLeg(
        coin="BTC",
        side=SIDE_BUY,
        qty=0.01,
        entry=100.0,
        stop=90.0,
        equity_at_entry=400.0,
        started_at=datetime.now(timezone.utc),
    )
    engine.dry_run = False
    engine.last_trend_stop_utc = {}
    engine.execution = SimpleNamespace(
        get_positions=lambda: {"BTC": {"quantity": 0.01}},
        clients={"BTC": SimpleNamespace(get_ticker=lambda: {"last": 100.0})},
    )
    engine.logger = SimpleNamespace(event=lambda *args, **kwargs: None)
    engine.notifier = SimpleNamespace(
        event=lambda *args, **kwargs: None,
        error=lambda *args, **kwargs: None,
    )
    calls: list[str] = []
    engine._ensure_trend_stop = lambda coin: calls.append(coin)
    engine._stop_trend = lambda reason: None

    engine._check_trend_risk()

    assert calls == ["BTC"]
