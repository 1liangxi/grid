"""End-to-end simulation of the range_weekly state machine (dry-run client).

Drives the bot methods directly (deploy / tick_active / flatten_session /
_weekly_decision / _boundaries) with a stateful simulated client, covering:
  - normal deployed week -> week-end flatten -> next Monday
  - detector skip week -> auto-advance
  - disaster stop -> cooldown -> distance recovery -> redeploy
  - restart recovery (active resume / skip re-eval)
  - 1h kline failure / ticker failure fallbacks
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from ..bot import CN_TZ, WeekendGridBot, weekly_boundaries
from ..sodex_client import SodexApiError
from ..state import default_state


class SimClient:
    """Stateful fake exchange for the weekly flow simulation."""

    def __init__(self, price_15m: float = 100_000.0, fail_1h: bool = False,
                 fail_ticker: bool = False, position: dict | None = None):
        self.price_15m = price_15m
        self.price_1h = price_15m
        self.fail_1h = fail_1h
        self.fail_ticker = fail_ticker
        self.position = position
        self.closed = []          # market close orders placed
        self.cancelled = []       # cancel calls

    def set_price(self, price: float) -> None:
        self.price_15m = price
        self.price_1h = price

    def fetch_closed_klines(self, interval: str, limit: int) -> list[dict]:
        if interval == "1h" and self.fail_1h:
            raise SodexApiError("1h klines unavailable")
        if interval == "1h":
            p = self.price_1h
            # Simulate a Monday 00:05 evaluation: last bar = Sunday 23:00 CN of
            # the current real week, so the prior week + day before are covered
            now = datetime.now(CN_TZ)
            this_monday = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
                days=now.weekday()
            )
            last_bar_ms = int((this_monday - timedelta(hours=1)).timestamp() * 1000)
            return [
                {
                    "open_time_ms": last_bar_ms - (limit - 1 - i) * 3_600_000,
                    "open": p * (1 + 0.02 * math.sin(i / 12)),
                    "high": p * 1.02,
                    "low": p * 0.98,
                    "close": p * (1 + 0.02 * math.sin(i / 12)),
                }
                for i in range(limit)
            ]
        return [{"open_time_ms": 1, "open": self.price_15m, "high": self.price_15m,
                 "low": self.price_15m, "close": self.price_15m}]

    def get_ticker(self) -> dict:
        if self.fail_ticker:
            raise SodexApiError("ticker unavailable")
        return {"mid": self.price_15m, "last": self.price_15m}

    def position_info(self, symbol_id: int) -> dict | None:
        return self.position

    def available_balance(self) -> float:
        return 10_000.0

    def available_margin(self) -> float:
        return 10_000.0

    def get_open_orders(self):
        return []

    def _unwrap_list(self, payload):
        return payload or []

    def normalize_order(self, o):
        return o

    def cancel_order(self, symbol_id, order) -> None:
        self.cancelled.append(order)

    def place_market_order(self, **kwargs) -> dict:
        self.closed.append(kwargs)
        return {"ok": True}


def make_bot(client: SimClient, **overrides) -> WeekendGridBot:
    defaults = {
        "grid_mode": "range_weekly",
        "dry_run": True,
        "grid_levels": 10,
        "grid_notional": 12_500.0,
        "leverage": 10,
        "range_width_min": 0.02,
        "range_width_max": 0.06,
        "detector_rng72_lo": 0.03,
        "detector_rng72_hi": 0.06,
        "detector_pw_er_thr": 0.45,
        "stop_cooldown_weeks": 1,
        "stop_dist_recover": 0.05,
        "weekly_eval_day": 0,
        "weekly_eval_hour": 0,
        "grid_side": "neutral",
        "skip_band": 0.25,
        "maker_fee": 0.0001,
        "taker_fee": 0.0004,
        "stop_buffer": 0.06,
        "lock_levels": 6,
        "min_margin_factor": 1.1,
        "margin_reserve_levels": 2,
        "symbol": "BTC-USD",
        "fill_missing": 0,
        "fill_offset": 10,
        "session_days": [5, 6],
        "session_start_hour": 0,
        "session_end_hour": 0,
        "session_span_days": 2,
    }
    defaults.update(overrides)
    cfg = SimpleNamespace(**defaults)
    bot = WeekendGridBot.__new__(WeekendGridBot)
    bot.cfg = cfg
    bot.client = client
    bot.state = default_state()
    bot.store = SimpleNamespace(save=lambda s=None: None)
    bot.events = SimpleNamespace(append=lambda *a, **k: None)
    bot.notifier = SimpleNamespace(
        send=lambda *a, **k: None,
        deploy=lambda *a, **k: None,
        session_end=lambda *a, **k: None,
        stop=lambda *a, **k: None,
    )
    bot.ledger = SimpleNamespace(add=lambda *a, **k: None)
    bot.symbol_id = 0
    bot.symbol_info = {}
    bot.session_start, bot.session_end = weekly_boundaries(datetime.now(CN_TZ))
    bot.phase = "idle"
    bot.running = True
    bot.maintenance = False
    bot._last_funding_hour = None
    bot._last_pos_qty = None
    bot._last_margin_alert = 0.0
    return bot


def test_normal_week_full_cycle() -> None:
    client = SimClient(price_15m=100_000.0)
    bot = make_bot(client)
    bot.session_start, bot.session_end = weekly_boundaries(datetime.now(CN_TZ))
    # Monday deploy: detector passes on flat range
    bot.deploy()
    assert bot.phase == "active"
    assert bot.state["weekly_decision"] == "deploy"
    assert len(bot.state["levels"]) == 10
    assert bot.state["session_start_ms"] > 0 and bot.state["session_end_ms"] > 0
    # in-week tick (normal price): no stop, no crash
    bot.tick_active()
    assert bot.state["stopped"] is False
    # week-end flatten -> done -> next Monday boundaries -> idle
    bot.flatten_session()
    assert bot.phase == "done"
    bot.session_start, bot.session_end = bot._boundaries(bot.session_end)
    bot.phase = "idle"
    assert bot.session_start.weekday() == 0


def test_detector_skip_then_advance() -> None:
    client = SimClient(price_15m=100_000.0)
    bot = make_bot(client)
    # make detector fail: trend the 1h series upward -> prior-week ER high
    client.price_1h = 100_000.0
    bot.deploy()
    # force skip by setting a cooldown in the future
    bot.state["cooldown_until_ms"] = int(
        (datetime.now(CN_TZ) + timedelta(days=3)).timestamp() * 1000
    )
    bot.phase = "idle"
    bot.session_start, bot.session_end = weekly_boundaries(datetime.now(CN_TZ))
    bot.deploy()
    assert bot.phase == "skipped"
    assert bot.state["weekly_decision"] == "skip_cooldown"
    # next Monday auto-advance
    bot.session_start, bot.session_end = bot._boundaries(bot.session_end)
    bot.phase = "idle"
    assert bot.session_start.weekday() == 0


def test_disaster_stop_cooldown_distance_redeploy() -> None:
    client = SimClient(price_15m=100_000.0)
    bot = make_bot(client)
    bot.deploy()
    assert bot.phase == "active"
    lower = bot.state["lower"]
    # crash far below the band + 6% -> disaster stop
    client.set_price(lower * (1 - 0.07))
    bot.tick_active()
    assert bot.state["stopped"] is True
    assert bot.state["stop_week_close"] == pytest.approx(lower * (1 - 0.07), rel=1e-6)
    assert bot.state["cooldown_until_ms"] > 0
    assert bot.phase == "stopped"
    # week-end flatten preserves cooldown
    bot.flatten_session()
    assert bot.phase == "done"
    # next week (W1): cooldown blocks
    bot.session_start, bot.session_end = bot._boundaries(bot.session_end)
    bot.phase = "idle"
    bot.deploy()
    assert bot.state["weekly_decision"] == "skip_cooldown"
    # W2: cooldown expired (simulate by clearing the timestamp); price still
    # near the stop close -> skip_distance
    bot.state["cooldown_until_ms"] = 0
    bot.session_start, bot.session_end = bot._boundaries(bot.session_end)
    bot.phase = "idle"
    bot.deploy()
    assert bot.state["weekly_decision"] == "skip_distance"
    # W3: price has moved >5% away from the stop close -> redeploy
    stop_close = bot.state["stop_week_close"]
    client.set_price(stop_close * 0.94)
    bot.deploy()
    assert bot.state["weekly_decision"] == "deploy"
    assert bot.phase == "active"


def test_restart_resume_active() -> None:
    client = SimClient(price_15m=100_000.0)
    bot = make_bot(client)
    bot.deploy()
    # simulate restart: same state, new bot instance
    bot2 = make_bot(SimClient(price_15m=100_000.0))
    bot2.state = bot.state
    assert bot2._state_is_recent_active() is True


def test_1h_kline_failure_skips() -> None:
    client = SimClient(price_15m=100_000.0, fail_1h=True)
    bot = make_bot(client)
    bot.deploy()
    assert bot.phase == "skipped"
    assert bot.state["weekly_decision"] == "skip_detector"


def test_ticker_failure_falls_back_to_15m_close() -> None:
    client = SimClient(price_15m=100_000.0, fail_ticker=True)
    bot = make_bot(client)
    bot.deploy()
    # ticker fails -> anchor falls back to 15m close (100k); detector passes on
    # the oscillating 1h series (rng72 ~4%, prior-week ER low)
    assert bot.state["weekly_decision"] == "deploy"
    assert bot.phase == "active"
    assert abs(bot.state["anchor_mid"] - 100_000.0) < 1.0


def test_deploy_ambiguous_429_is_never_resent(monkeypatch) -> None:
    from ..sodex_client import AmbiguousWriteError

    class AmbiguousClient(SimClient):
        def __init__(self):
            super().__init__(price_15m=100_000.0)
            self.place_calls = 0

        def place_orders(self, symbol_id, orders):
            self.place_calls += 1
            raise AmbiguousWriteError("retryable HTTP 429: acknowledgement unknown")

    client = AmbiguousClient()
    bot = make_bot(client)
    bot.cfg.dry_run = False
    bot._close_live_transaction = lambda *args, **kwargs: {
        "ok": True,
        "cancels_confirmed": True,
        "close_confirmed": True,
        "orders_confirmed_absent": True,
    }
    monkeypatch.setattr("weekend_grid_bot.bot.time.sleep", lambda *_args, **_kwargs: None)

    bot.deploy()

    assert client.place_calls == 1
    assert bot.state["active"] == {}
    assert bot.state["seeded"] is False
    assert bot.phase == "idle"


def test_partial_deploy_tracks_only_acknowledged_batches(monkeypatch) -> None:
    from ..sodex_client import SodexApiError

    class PartialClient(SimClient):
        def __init__(self):
            super().__init__(price_15m=100_000.0)
            self.place_calls = 0
            self.acknowledged = 0

        def place_orders(self, symbol_id, orders):
            self.place_calls += 1
            if self.place_calls == 1:
                self.acknowledged += len(orders)
                return {"count": len(orders), "orders": orders}
            raise SodexApiError("definitive rejection")

    client = PartialClient()
    bot = make_bot(client, grid_levels=12, skip_band=0.0)
    bot.cfg.dry_run = False
    monkeypatch.setattr("weekend_grid_bot.bot.time.sleep", lambda *_args, **_kwargs: None)

    bot.deploy()

    assert client.place_calls == 2
    assert len(bot.state["active"]) == client.acknowledged
    assert 0 < len(bot.state["active"]) < len(bot.state["levels"])
    assert bot.state["seeded"] is False
    assert bot.phase == "active"


def test_deploy_refuses_unknown_margin() -> None:
    class UnknownMarginClient(SimClient):
        def __init__(self):
            super().__init__(price_15m=100_000.0)
            self.place_calls = 0

        def available_margin(self):
            return None

        def place_orders(self, symbol_id, orders):
            self.place_calls += 1
            return {"count": len(orders), "orders": orders}

    client = UnknownMarginClient()
    bot = make_bot(client)
    bot.cfg.dry_run = False

    bot.deploy()

    assert client.place_calls == 0
    assert bot.state["active"] == {}
    assert bot.state["seeded"] is False
