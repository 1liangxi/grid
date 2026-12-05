from __future__ import annotations

from types import SimpleNamespace

from weekend_grid_bot import bot as botmod
from weekend_grid_bot import grid as gridmod
from weekend_grid_bot.bot import WeekendGridBot
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


class _FakeClient:
    def fetch_closed_klines(self, _interval: str, limit: int = 8):
        assert limit == 8
        return [{"close": 100.0}]

    @staticmethod
    def recent_trade_clord_ids():
        return set()

    @staticmethod
    def available_margin():
        return 10_000.0

    @staticmethod
    def get_ticker():
        return {}


def _planner_result() -> dict:
    order = {
        "level_index": 4,
        "side": SIDE_SELL,
        "price": 101.0,
        "size": 1.0,
        "reduce_only": False,
        "_replacement_retry": True,
    }
    marker = {
        "_replacement_pending": True,
        "_target_level_index": 4,
        "level_index": None,
        "side": SIDE_SELL,
        "price": 101.0,
        "size": 1.0,
        "reduce_only": False,
    }
    return {
        "intents": [gridmod.Intent(kind="place", order=dict(order))],
        "next_active": {"replace-pending:2:4": marker},
        "fills": [],
        "completed_rungs": 0,
        "lost": [],
    }


def test_tick_active_second_round_sends_one_replacement_after_reject(monkeypatch) -> None:
    """Planner marker + legacy retry queue must collapse before live placement.

    First tick: the planner replacement is explicitly rejected, so the caller
    records the legacy retry entry while the durable planner marker remains.
    Second tick after the retry gap: both sources produce the same SELL intent.
    tick_active() must send only one exchange write while inventory is unlocked.
    """
    bot = WeekendGridBot.__new__(WeekendGridBot)
    bot.cfg = SimpleNamespace(
        dry_run=False,
        stop_buffer=0.02,
        lock_levels=6,
        retry_gap_ms=60_000,
        leverage=3,
        grid_notional=1_200.0,
        grid_levels=10,
        margin_reserve_levels=2,
        grid_side="neutral",
        skip_band=0.25,
        maker_fee=0.0001,
    )
    bot.client = _FakeClient()
    bot.symbol_id = 1
    bot.state = {
        "lower": 90.0,
        "upper": 110.0,
        "active": {},
        "fill_missing": None,
        "anchor_mid": 100.0,
        "size_base": 1.0,
        "seeded": True,
        "fees_estimate": 0.0,
        "completed_rungs": 0,
        "grid_profit": 0.0,
        "funding_estimate": 0.0,
        "retry_queue": [],
        "frozen_orders": {},
        "suspect": {},
    }
    bot.store = SimpleNamespace(save=lambda _state: None)
    bot.events = SimpleNamespace(append=lambda *_args, **_kwargs: None)
    bot.notifier = SimpleNamespace(send=lambda *_args, **_kwargs: None)
    bot._last_pos_qty = 0.0
    bot._last_margin_alert = 0.0

    built = gridmod.build_absolute_grid(95.0, 105.0, 10, tick=0.01)
    unrelated_open = {
        "orderID": "existing-order",
        "clOrdID": "existing-cl",
        "side": SIDE_BUY,
        "price": built.levels[1],
        "size": 1.0,
    }
    bot._fetch_open_orders = lambda: [dict(unrelated_open)]
    bot._safe_position = lambda: {"quantity": 0.0}
    bot._classify_suspects = lambda *_args, **_kwargs: (set(), set())
    bot._build_built_grid = lambda: built
    bot._funding_estimate = lambda _close: None
    monkeypatch.setattr(gridmod, "plan", lambda **_kwargs: _planner_result())

    now = [1_000.0]
    monkeypatch.setattr(botmod.time, "time", lambda: now[0])

    sent_batches: list[list[gridmod.Intent]] = []

    def place_intents(intents: list[gridmod.Intent]):
        sent_batches.append(list(intents))
        if len(sent_batches) == 1:
            assert len(intents) == 1
            return [{"clOrdID": None, "ok": False, "intent": intents[0]}]
        return [
            {"clOrdID": f"accepted-{idx}", "ok": True, "intent": intent}
            for idx, intent in enumerate(intents, start=1)
        ]

    bot._place_intents = place_intents

    bot.tick_active()
    assert len(bot.state["retry_queue"]) == 1
    assert bot.state["retry_queue"][0]["level_index"] == 4
    assert bot.state["retry_queue"][0]["side"] == SIDE_SELL

    now[0] += 61.0
    bot.tick_active()

    assert len(sent_batches) == 2
    second = [intent for intent in sent_batches[1] if intent.kind == "place"]
    assert len(second) == 1
    assert second[0].order is not None
    assert second[0].order["level_index"] == 4
    assert second[0].order["side"] == SIDE_SELL
