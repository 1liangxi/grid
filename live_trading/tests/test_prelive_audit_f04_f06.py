"""P1 findings F04 and F06 from the 2026-09-16/17 pre-live audit.

F04: the venue grid stop covered `|net| + one grid level`, but a machine that is
off leaves its non-reduce-only rungs resting at the exchange. The audit's K probe:
1 unit long, a stop covering 2, three buy rungs fill while nobody is watching, the
net reaches 4, the stop closes 2, and 2 units remain with another non-stop order
still live. Any cover that assumes "at most one more fill" is therefore not a
bound on the reachable inventory.

F06: the watchdog decided the owner was gone and then acted, but it never *held*
the account while acting, so a supervisor restart could take the trading lock in
the gap and both processes would write the same account.

Each test is written to fail against the audited behaviour.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from live_trading.engine import GridLeg, LiveEngine
from live_trading.instance_lock import InstanceLock
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL
from weekend_grid_bot.grid import build_range_weekly_grid

ANCHOR = 100.0
WIDTH = 0.10
SIZE_BASE = 1.0


# --------------------------------------------------------------------------
# F04 · cover the inventory a blackout can actually reach
# --------------------------------------------------------------------------


class FakeGridVenue:
    def __init__(self, *, quantity: float, orders: dict | None = None, tick: float = 0.01):
        self.orders = [dict(order) for order in (orders or [])]
        self.cancelled: list[str] = []
        self.placed: list[dict] = []
        self.history: dict[str, dict] = {}
        self.position = {"quantity": quantity, "entry_price": ANCHOR, "liquidation_price": 0.0}
        self.cancel_works = True
        self.confirm_standing = True
        self.fail_place = False
        self.states = {
            "ETH": SimpleNamespace(
                symbol="ETH",
                symbol_id=7,
                symbol_info={
                    "tickSize": tick,
                    "stepSize": 0.01,
                    "pricePrecision": 2,
                    "quantityPrecision": 2,
                    "minQuantity": 0.01,
                    "lastTradePrice": ANCHOR,
                },
                client=SimpleNamespace(
                    cancel_order=self._cancel,
                    order_history_by_clord_id=lambda identity: self.history.get(identity),
                    get_ticker=lambda: {"mid": ANCHOR, "last": ANCHOR},
                    recent_trade_clord_ids=lambda limit: set(),
                ),
            )
        }

    def _cancel(self, symbol_id, order):
        identity = str(order.get("clOrdID") or "")
        self.cancelled.append(identity)
        if self.cancel_works:
            self.orders = [
                item for item in self.orders if str(item.get("clOrdID") or "") != identity
            ]
        return {"ok": True}

    def get_open_orders_for(self, coin):
        return [dict(order) for order in self.orders]

    def get_open_orders(self):
        return {"ETH": [dict(order) for order in self.orders]}

    def get_positions(self):
        return {"ETH": dict(self.position)}

    def cancel_and_confirm_open_orders(self, coin, **kwargs):
        if self.cancel_works:
            self.orders = []
        return self.cancel_works

    def cancel_all_open_orders(self, coin):
        return 0

    def flatten_position(self, coin):
        return True

    def confirm_order_identities_absent(self, coin, identities, **kwargs):
        return self.cancel_works

    def place_stop_loss(self, coin, stop_price, quantity=None, *, entry_side=None, cl_ord_id=None):
        if self.fail_place:
            raise RuntimeError("venue rejected")
        order = {
            "clOrdID": cl_ord_id,
            "side": SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY,
            "stop_price": float(stop_price),
            "size": float(quantity or 0.0),
            "modifier": 2,
            "reduce_only": True,
        }
        self.placed.append(order)
        self.orders.append(order)
        return order

    def confirm_protective_stop(self, coin, cl_ord_id, **kwargs):
        from live_trading.execution_semantics import ProtectiveStopConfirmation, ProtectiveStopState

        state = "STANDING" if self.confirm_standing else "UNKNOWN"
        return ProtectiveStopConfirmation(state, cl_ord_id)

    @staticmethod
    def _order_identity(order):
        if order.get("clOrdID"):
            return ("clOrdID", str(order["clOrdID"]))
        return None


class FakeLogger:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def event(self, kind, **data):
        self.events.append((kind, data))


class FakeNotifier:
    def __init__(self):
        self.errors: list[tuple[str, str]] = []
        self.events: list[tuple[str, str]] = []

    def error(self, tag, message):
        self.errors.append((tag, message))

    def event(self, tag, message):
        self.events.append((tag, message))


def build_engine(venue, *, quantity: float) -> LiveEngine:
    engine = LiveEngine.__new__(LiveEngine)
    engine.dry_run = False
    engine.supports_venue_protection = True
    engine.execution = venue
    engine.logger = FakeLogger()
    engine.notifier = FakeNotifier()
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.trend_leg = None
    engine.last_grid_stop = {}
    engine.grid_signal_cache = {"ETH": {}}
    engine._pause_hook = lambda seconds: None
    engine.grid_leg = GridLeg(
        coin="ETH",
        anchor=ANCHOR,
        width=WIDTH,
        levels=10,
        notional=1000.0,
        started_at=datetime.now(timezone.utc) - timedelta(hours=2),
        scheduled_end_at=datetime.now(timezone.utc) + timedelta(days=5),
        grid=build_range_weekly_grid(ANCHOR, WIDTH, 10, 0.01),
        size_base=SIZE_BASE,
        disaster_stop=0.08,
    )
    engine.grid_leg.prev_active = {}
    engine.grid_leg.seeded = True
    return engine


def rung(identity: str, side: int, price: float, size: float = SIZE_BASE) -> dict:
    return {
        "clOrdID": identity,
        "side": side,
        "price": price,
        "size": size,
        "modifier": 1,
        "reduce_only": False,
    }


class TestF04BlackoutInventory:
    def test_the_cover_counts_the_orders_that_can_still_fill(self):
        """The audit's K probe: 1 long, three buy rungs, cover must reach 4."""
        venue = FakeGridVenue(
            quantity=1.0,
            orders=[
                rung("livegrid-ETH-b1", SIDE_BUY, ANCHOR * 0.95),
                rung("livegrid-ETH-b2", SIDE_BUY, ANCHOR * 0.94),
                rung("livegrid-ETH-b3", SIDE_BUY, ANCHOR * 0.93),
            ],
        )
        engine = build_engine(venue, quantity=1.0)

        engine._ensure_grid_stop()

        assert venue.placed, "a stop must be armed"
        cover = float(venue.placed[-1]["size"])
        assert cover >= 4.0, (
            f"cover {cover} must reach the inventory a blackout can reach: "
            f"1 held + 3 resting buys = 4"
        )

    def test_a_short_position_counts_the_sell_rungs(self):
        venue = FakeGridVenue(
            quantity=-1.0,
            orders=[
                rung("livegrid-ETH-s1", SIDE_SELL, ANCHOR * 1.05),
                rung("livegrid-ETH-s2", SIDE_SELL, ANCHOR * 1.06),
            ],
        )
        engine = build_engine(venue, quantity=-1.0)

        engine._ensure_grid_stop()

        cover = float(venue.placed[-1]["size"])
        assert cover >= 3.0, "1 short + 2 resting sells = 3 reachable"

    def test_reducing_orders_do_not_inflate_the_cover(self):
        """Only the side that increases the position can deepen the exposure."""
        venue = FakeGridVenue(
            quantity=1.0,
            orders=[
                rung("livegrid-ETH-b1", SIDE_BUY, ANCHOR * 0.95),
                rung("livegrid-ETH-s1", SIDE_SELL, ANCHOR * 1.05),
                rung("livegrid-ETH-s2", SIDE_SELL, ANCHOR * 1.06),
            ],
        )
        engine = build_engine(venue, quantity=1.0)

        engine._ensure_grid_stop()

        cover = float(venue.placed[-1]["size"])
        assert cover == pytest.approx(2.0 + SIZE_BASE), (
            "1 held + 1 buy rung, plus the one-level buffer; sells reduce"
        )

    def test_unprotected_inventory_pulls_the_orders_that_could_grow_it(self):
        """The audit's remedy: do not leave increase-capable orders unmanaged."""
        venue = FakeGridVenue(
            quantity=1.0,
            orders=[
                rung("livegrid-ETH-b1", SIDE_BUY, ANCHOR * 0.95),
                rung("livegrid-ETH-b2", SIDE_BUY, ANCHOR * 0.94),
                rung("livegrid-ETH-s1", SIDE_SELL, ANCHOR * 1.05),
            ],
        )
        venue.confirm_standing = False  # the stop cannot be confirmed
        engine = build_engine(venue, quantity=1.0)

        engine._ensure_grid_stop()

        assert engine.account_safety_latched is True
        assert "livegrid-ETH-b1" in venue.cancelled
        assert "livegrid-ETH-b2" in venue.cancelled
        assert "livegrid-ETH-s1" not in venue.cancelled, (
            "a reducing order cannot deepen the exposure and may stay"
        )
        kinds = [kind for kind, _ in engine.logger.events]
        assert "grid_increase_orders_pulled" in kinds


# --------------------------------------------------------------------------
# F06 · the account has one owner, and the watchdog takes it before acting
# --------------------------------------------------------------------------


class TestF06AccountControl:
    def test_the_watchdog_holds_the_account_while_it_acts(self, tmp_path):
        """A restart in the gap must not be able to take the account."""
        lock = tmp_path / "live_trading.lock"
        lock.write_text("424242", encoding="utf-8")  # a dead owner
        engine_lock = InstanceLock("live_trading")
        engine_lock.path = lock

        from live_trading.watchdog import acquire_account_control

        held = acquire_account_control(lock)
        assert held is not None, "a dead owner's account control is acquirable"
        try:
            with pytest.raises(RuntimeError):
                InstanceLock("live_trading").acquire_with_path(lock)
        finally:
            held.release()
        # Released: a new engine can start.
        again = InstanceLock("live_trading").acquire_with_path(lock)
        again.release()

    def test_the_watchdog_refuses_to_act_when_a_live_owner_holds_it(self, tmp_path):
        lock = tmp_path / "live_trading.lock"
        lock.write_text(str(os.getpid()), encoding="utf-8")

        from live_trading.watchdog import acquire_account_control

        assert acquire_account_control(lock) is None

    def test_the_engine_latches_and_stops_writing_when_it_loses_control(self, tmp_path):
        lock = tmp_path / "live_trading.lock"
        lock.write_text(str(os.getpid()), encoding="utf-8")
        venue = FakeGridVenue(quantity=1.0)
        engine = build_engine(venue, quantity=1.0)
        engine.instance_lock = SimpleNamespace(path=lock)

        assert engine._account_control_held() is True

        # Something else took the account (a watchdog after our lock went stale).
        lock.write_text("424242", encoding="utf-8")

        assert engine._account_control_held() is False
        with pytest.raises(Exception):
            engine._require_account_control()
        assert engine.account_safety_latched is True
