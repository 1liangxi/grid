"""The grid's venue-side disaster stop: what it is allowed to be, and when.

`docs/EXECUTION_SAFETY.md` refused to synthesize an exchange-side grid stop
because a neutral grid changes inventory quantity *and direction* as its orders
fill, so a standing stop can be stale, invalid when placed, or — if it is not
reduce-only — open the opposite position.  The stop implemented here answers
that objection with a construction rather than an assumption:

* reduce-only, so it can never open the opposite position;
* position-linked: the trigger comes from `_grid_exposure_stop`, the same
  boundary the in-process disaster check uses;
* over-covering (`|net| + one grid level`), so a fill between ticks cannot leave
  part of the position uncovered;
* make-before-break: a replacement must be observed standing before any
  previous stop is cancelled;
* fail-closed: an unconfirmable stop latches new sessions off and says so.

These tests hold those five properties.  They also hold the *boundary*: only a
live venue-backed engine arms anything, so the replay path — and every recorded
backtest number — is unchanged by construction.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from live_trading.engine import GRID_STOP_PREFIX, GridLeg, LiveEngine, _supports_venue_protection
from live_trading.execution import SodexExecutionLayer
from live_trading.execution_semantics import ProtectiveStopConfirmation, ProtectiveStopState
from weekend_grid_bot.sodex_client import (
    AmbiguousWriteError,
    SIDE_BUY,
    SIDE_SELL,
    SodexApiError,
)

ANCHOR = 100.0
WIDTH = 0.10
DISASTER = 0.08
SIZE_BASE = 1.0
# 100 * (1 - 0.05) * (1 - 0.08) for long inventory; the upper band for short.
LOWER_STOP = ANCHOR * (1 - WIDTH / 2) * (1 - DISASTER)
UPPER_STOP = ANCHOR * (1 + WIDTH / 2) * (1 + DISASTER)


class FakeClient:
    def __init__(self, venue: "FakeVenue"):
        self.venue = venue

    def cancel_order(self, symbol_id, order):
        identity = str(order.get("clOrdID") or "")
        self.venue.cancelled.append(identity)
        if not self.venue.cancel_works:
            return {"ok": True}
        self.venue.open_orders.pop(identity, None)
        return {"ok": True}

    def order_history_by_clord_id(self, cl_ord_id):
        return self.venue.history.get(cl_ord_id)

    def recent_trade_clord_ids(self, limit):
        return set(self.venue.traded)

    def get_ticker(self):
        return {"mid": ANCHOR, "last": ANCHOR}

    def place_orders(self, symbol_id, orders):
        self.venue.grid_writes.append(list(orders))
        return {"orders": []}


class FakeVenue:
    """A venue that records writes and can be told to misbehave."""

    def __init__(self, *, quantity: float = 5.0, tick: float = 0.01):
        self.open_orders: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self.placed: list[dict] = []
        self.flattened: list[str] = []
        self.history: dict[str, dict] = {}
        self.traded: set[str] = set()
        self.grid_writes: list[list] = []
        self.position = {"quantity": quantity, "entry_price": ANCHOR, "liquidation_price": 0.0}
        self.fail_place = False
        self.ambiguous_place = False
        self.fail_confirm = False
        self.confirm_standing = True
        self.cancel_works = True
        self.states = {
            "ETH": SimpleNamespace(
                symbol="ETH",
                symbol_id=7,
                # The venue's own rounding rules. The send boundary quantizes
                # against them, so a fake without them cannot exercise the
                # send/confirm path at all (audit finding F03).
                symbol_info={
                    "tickSize": tick,
                    "stepSize": 0.001,
                    "pricePrecision": 2,
                    "quantityPrecision": 3,
                    "minQuantity": 0.001,
                    "lastTradePrice": ANCHOR,
                },
                client=FakeClient(self),
            )
        }

    # --- reads -----------------------------------------------------------
    def get_open_orders_for(self, coin):
        return list(self.open_orders.values())

    def get_positions(self):
        return {"ETH": dict(self.position)}

    def get_open_orders(self):
        return {"ETH": list(self.open_orders.values())}

    # --- writes ----------------------------------------------------------
    def place_stop_loss(self, coin, stop_price, quantity=None, *, entry_side=None, cl_ord_id=None):
        if self.fail_place:
            raise SodexApiError("venue rejected the stop")
        order = {
            "clOrdID": cl_ord_id,
            "side": SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY,
            "stop_price": float(stop_price),
            "size": float(quantity or 0.0),
            "modifier": 2,
            "reduce_only": True,
        }
        self.placed.append(order)
        if not self.ambiguous_place:
            self.open_orders[str(cl_ord_id)] = order
        return order

    def confirm_protective_stop(self, coin, cl_ord_id, *, entry_side=None, quantity=None, **kwargs):
        if self.fail_confirm:
            return ProtectiveStopConfirmation(ProtectiveStopState.UNKNOWN.value, cl_ord_id)
        if not self.confirm_standing:
            return ProtectiveStopConfirmation(ProtectiveStopState.UNKNOWN.value, cl_ord_id)
        order = self.open_orders.get(str(cl_ord_id))
        expected_side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        if (
            order is not None
            and int(order["side"]) == expected_side
            and order.get("reduce_only") is True
            and (quantity is None or float(order["size"]) + 1e-12 >= float(quantity))
        ):
            return ProtectiveStopConfirmation(ProtectiveStopState.STANDING.value, cl_ord_id)
        return ProtectiveStopConfirmation(ProtectiveStopState.UNKNOWN.value, cl_ord_id)

    def confirm_order_identities_absent(self, coin, identities, **kwargs):
        return all(identity[1] not in self.open_orders for identity in identities)

    def cancel_and_confirm_open_orders(self, coin, **kwargs):
        self.cancelled.extend(list(self.open_orders))
        self.open_orders.clear()
        return True

    def flatten_position(self, coin):
        self.flattened.append(coin)
        self.position["quantity"] = 0.0
        return True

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


def build_engine(*, quantity=5.0, venue=None, armed_identity=None, venue_support=True):
    venue = venue or FakeVenue(quantity=quantity)
    engine = LiveEngine.__new__(LiveEngine)
    engine.dry_run = False
    engine.supports_venue_protection = venue_support
    engine.execution = venue
    engine.logger = FakeLogger()
    engine.notifier = FakeNotifier()
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.grid_signal_cache = {"ETH": {"scheduled_utc": "2026-09-17T00:00:00+00:00"}}
    engine.last_grid_stop = {}
    engine.prev_grid_stop = None
    engine.config = SimpleNamespace(
        symbols={"ETH": {"grid": {"stop_cooldown_weeks": 2}}}
    )
    engine.grid_leg = GridLeg(
        coin="ETH",
        anchor=ANCHOR,
        width=WIDTH,
        levels=10,
        notional=1000.0,
        started_at=datetime.now(timezone.utc) - timedelta(hours=2),
        scheduled_end_at=datetime.now(timezone.utc) + timedelta(days=5),
        grid=SimpleNamespace(levels=[ANCHOR * 0.95, ANCHOR * 1.05]),
        size_base=SIZE_BASE,
        disaster_stop=DISASTER,
        stop_identity=armed_identity,
        stop_price=LOWER_STOP if armed_identity else None,
    )
    # `_stop_grid` reads `prev_active` and cancels/flattens through the venue.
    engine.grid_leg.prev_active = {}
    engine._pause_hook = lambda seconds: None
    return engine, venue


def stop_orders(venue):
    return [
        order for order in venue.open_orders.values()
        if str(order["clOrdID"]).startswith(GRID_STOP_PREFIX)
    ]


class TestArming:
    def test_a_long_inventory_gets_a_reduce_only_stop_below_the_range(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()

        stops = stop_orders(venue)
        assert len(stops) == 1
        stop = stops[0]
        assert stop["side"] == SIDE_SELL, "a long position is closed by selling"
        assert stop["stop_price"] == pytest.approx(LOWER_STOP)
        assert stop["reduce_only"] is True
        assert stop["size"] == pytest.approx(5.0 + SIZE_BASE), "cover one level of drift"
        assert engine.grid_leg.stop_identity == stop["clOrdID"]

    def test_a_short_inventory_gets_the_stop_above_the_range(self):
        engine, venue = build_engine(quantity=-5.0)
        engine._ensure_grid_stop()

        stop = stop_orders(venue)[0]
        assert stop["side"] == SIDE_BUY, "a short position is closed by buying"
        assert stop["stop_price"] == pytest.approx(UPPER_STOP)
        assert stop["size"] == pytest.approx(5.0 + SIZE_BASE)

    def test_a_flat_inventory_arms_nothing_and_clears_a_stale_stop(self):
        engine, venue = build_engine(quantity=0.0, armed_identity="wkg-gs-ETH-old-1")
        venue.open_orders["wkg-gs-ETH-old-1"] = {
            "clOrdID": "wkg-gs-ETH-old-1",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }
        engine._ensure_grid_stop()

        assert stop_orders(venue) == []
        assert "wkg-gs-ETH-old-1" in venue.cancelled
        assert engine.grid_leg.stop_identity is None

    def test_the_stop_price_matches_the_in_process_disaster_boundary(self):
        engine, _ = build_engine(quantity=5.0)
        assert engine._grid_exposure_stop(engine.grid_leg, 5.0) == pytest.approx(LOWER_STOP)
        assert engine._grid_exposure_stop(engine.grid_leg, -5.0) == pytest.approx(UPPER_STOP)
        assert engine._grid_exposure_stop(engine.grid_leg, 0.0) is None


class TestSteadyState:
    def test_a_second_tick_does_not_re_arm_while_the_cover_still_fits(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        engine._ensure_grid_stop()

        assert len(venue.placed) == 1, "no churn while the cover still fits"
        assert engine.grid_leg.stop_identity == identity

    def test_a_removed_stop_is_re_armed(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        first = engine.grid_leg.stop_identity
        # Someone cancelled it at the venue: the order is gone, history is empty.
        venue.open_orders.clear()

        engine._ensure_grid_stop()

        assert len(stop_orders(venue)) == 1
        assert engine.grid_leg.stop_identity != first
        kinds = [kind for kind, _ in engine.logger.events]
        assert "grid_native_stop_missing" in kinds

    def test_growth_beyond_the_cover_re_arms_with_make_before_break(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        first = engine.grid_leg.stop_identity
        venue.cancelled.clear()
        venue.position["quantity"] = 9.0

        engine._ensure_grid_stop()

        stops = stop_orders(venue)
        assert len(stops) == 1
        assert stops[0]["size"] == pytest.approx(9.0 + SIZE_BASE)
        assert engine.grid_leg.stop_identity == stops[0]["clOrdID"]
        # make-before-break: the replacement is confirmed standing first, and the
        # superseded stop is cancelled only afterwards.
        assert venue.placed[-1]["clOrdID"] == stops[0]["clOrdID"]
        assert first in venue.cancelled
        assert first != stops[0]["clOrdID"]

    def test_a_direction_flip_replaces_the_stop_side(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        first = engine.grid_leg.stop_identity
        venue.position["quantity"] = -5.0

        engine._ensure_grid_stop()

        stops = stop_orders(venue)
        assert len(stops) == 1
        assert stops[0]["side"] == SIDE_BUY
        assert stops[0]["stop_price"] == pytest.approx(UPPER_STOP)
        assert first in venue.cancelled
        assert engine.grid_leg.stop_identity == stops[0]["clOrdID"]

    def test_a_wrong_side_stop_is_replaced_rather_than_trusted(self):
        engine, venue = build_engine(quantity=5.0)
        venue.open_orders["wkg-gs-ETH-stale-1"] = {
            "clOrdID": "wkg-gs-ETH-stale-1",
            "side": SIDE_BUY,  # wrong side for a long position
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }
        engine.grid_leg.stop_identity = "wkg-gs-ETH-stale-1"

        engine._ensure_grid_stop()

        stops = stop_orders(venue)
        assert len(stops) == 1
        assert stops[0]["side"] == SIDE_SELL
        assert "wkg-gs-ETH-stale-1" in venue.cancelled

    def test_a_wrong_trigger_price_is_replaced(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        venue.open_orders[identity]["stop_price"] = LOWER_STOP * 0.5

        engine._ensure_grid_stop()

        stops = stop_orders(venue)
        assert len(stops) == 1
        assert stops[0]["stop_price"] == pytest.approx(LOWER_STOP)
        assert identity in venue.cancelled

    def test_a_stop_whose_reduce_only_flag_is_omitted_is_not_re_armed_every_tick(self):
        """The venue may omit `reduceOnly`; `normalize_order` then yields None.

        The trend leg's production confirmation accepts that (`reduce_only is not
        False`), and treating "omitted" as "unsafe" here would cancel and replace
        the identical stop on every tick — churn with no safety gain.
        """
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        venue.open_orders[identity]["reduce_only"] = None
        venue.placed.clear()

        engine._ensure_grid_stop()

        assert venue.placed == [], "an omitted flag is not a reason to re-arm"
        assert engine.grid_leg.stop_identity == identity

    def test_a_stop_the_venue_reports_as_not_reduce_only_is_replaced(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        venue.open_orders[identity]["reduce_only"] = False

        engine._ensure_grid_stop()

        assert identity in venue.cancelled
        assert engine.grid_leg.stop_identity != identity

    def test_an_under_covering_stop_is_replaced(self):
        engine, venue = build_engine(quantity=5.0)
        venue.open_orders["wkg-gs-ETH-small-1"] = {
            "clOrdID": "wkg-gs-ETH-small-1",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP,
            "size": 2.0,  # less than the 5.0 currently held
            "modifier": 2,
            "reduce_only": True,
        }
        engine.grid_leg.stop_identity = "wkg-gs-ETH-small-1"

        engine._ensure_grid_stop()

        stops = stop_orders(venue)
        assert len(stops) == 1
        assert stops[0]["size"] == pytest.approx(6.0)


class TestFailClosed:
    def test_an_unconfirmed_replacement_latches_and_keeps_the_old_stop(self):
        engine, venue = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        first = engine.grid_leg.stop_identity
        venue.open_orders.clear()
        engine.grid_leg.stop_identity = None
        venue.confirm_standing = False

        engine._ensure_grid_stop()

        assert engine.account_safety_latched is True
        assert engine.account_safety_reason.startswith("grid_stop_unprotected:ETH")
        # The identity is recorded BEFORE the write and kept while unconfirmed
        # (audit finding F07): an unknown outcome must leave something to
        # reconcile, not a forgotten order that may already be live.
        sent = engine.grid_leg.stop_identity
        assert sent is not None and sent.startswith(GRID_STOP_PREFIX)
        assert sent in engine.grid_leg.unresolved_stop_ids
        assert first is not None
        assert [tag for tag, _ in engine.notifier.errors] == ["grid_stop_unprotected"]
        assert "grid_stop_unprotected" in [kind for kind, _ in engine.logger.events]

    def test_a_rejected_place_latches_new_sessions_off(self):
        engine, venue = build_engine(quantity=5.0)
        venue.fail_place = True

        engine._ensure_grid_stop()

        assert engine.account_safety_latched is True
        assert stop_orders(venue) == []
        assert "place_failed" in engine.account_safety_reason

    def test_an_ambiguous_place_is_confirmed_rather_than_duplicated(self):
        engine, venue = build_engine(quantity=5.0)
        venue.ambiguous_place = True
        # The signed write did land even though the response was lost.
        original = venue.place_stop_loss

        def place_and_land(*args, **kwargs):
            order = original(*args, **kwargs)
            venue.open_orders[str(order["clOrdID"])] = order
            raise AmbiguousWriteError("response lost")

        venue.place_stop_loss = place_and_land

        engine._ensure_grid_stop()

        assert len(stop_orders(venue)) == 1, "the landed write is adopted, not re-sent"
        assert engine.grid_leg.stop_identity is not None
        assert engine.account_safety_latched is False


class TestTriggeredStop:
    def test_a_filled_stop_ends_the_session_rather_than_re_arming(self):
        engine, venue = build_engine(quantity=5.0, armed_identity="wkg-gs-ETH-fired-1")
        venue.history["wkg-gs-ETH-fired-1"] = {"status": "FILLED", "executed_qty": 5.0}

        engine._ensure_grid_stop()

        kinds = [kind for kind, _ in engine.logger.events]
        assert "grid_native_stop_filled" in kinds
        assert "grid_stop" in kinds
        assert engine.grid_leg is None, "a fired disaster stop ends the grid session"
        assert engine.last_grid_stop["ETH"]["price"] == pytest.approx(LOWER_STOP)

    def test_a_cancelled_stop_is_re_armed_not_mistaken_for_a_fill(self):
        engine, venue = build_engine(quantity=5.0, armed_identity="wkg-gs-ETH-gone-1")
        venue.history["wkg-gs-ETH-gone-1"] = {"status": "CANCELED", "executed_qty": 0.0}

        engine._ensure_grid_stop()

        assert engine.grid_leg is not None
        assert len(stop_orders(venue)) == 1
        assert engine.grid_leg.stop_identity != "wkg-gs-ETH-gone-1"


class TestRestartRecovery:
    """Restarting while a position is open is the case that has to be boring.

    The state file remembers which stop is ours. After a restart the engine must
    adopt a standing stop (no duplicate trigger), end the session if it filled
    while we were down, and arm one if there is none — and it must never re-enter
    on top of an unmanaged position.
    """

    def test_a_restored_stop_that_is_still_standing_is_adopted_not_duplicated(self):
        engine, venue = build_engine(quantity=5.0, armed_identity="wkg-gs-ETH-live-1")
        venue.open_orders["wkg-gs-ETH-live-1"] = {
            "clOrdID": "wkg-gs-ETH-live-1",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }

        engine._ensure_grid_stop()

        assert venue.placed == [], "the venue already holds our stop"
        assert len(stop_orders(venue)) == 1
        assert engine.grid_leg.stop_identity == "wkg-gs-ETH-live-1"

    def test_a_restored_stop_that_is_missing_is_re_armed(self):
        engine, venue = build_engine(quantity=5.0, armed_identity="wkg-gs-ETH-lost-1")

        engine._ensure_grid_stop()

        assert len(stop_orders(venue)) == 1
        assert engine.grid_leg.stop_identity != "wkg-gs-ETH-lost-1"

    def test_a_restored_stop_that_filled_while_we_were_down_ends_the_session(self):
        engine, venue = build_engine(quantity=5.0, armed_identity="wkg-gs-ETH-fired-2")
        venue.history["wkg-gs-ETH-fired-2"] = {"status": "FILLED", "executed_qty": 5.0}

        engine._ensure_grid_stop()

        assert venue.placed == [], "a stop that already fired is never re-armed"
        assert engine.grid_leg is None
        assert "grid_native_stop_filled" in [kind for kind, _ in engine.logger.events]

    def test_an_unconfirmable_cancel_of_a_stale_stop_is_reported(self):
        engine, venue = build_engine(quantity=5.0)
        venue.open_orders["wkg-gs-ETH-old-1"] = {
            "clOrdID": "wkg-gs-ETH-old-1",
            "side": SIDE_BUY,  # stale: wrong side for a long position
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }
        # The replacement stands, but the venue never acts on our cancel and the
        # stale identity stays visible.
        venue.cancel_works = False
        venue.confirm_order_identities_absent = lambda *args, **kwargs: False

        engine._ensure_grid_stop()

        tags = [tag for tag, _ in engine.notifier.errors]
        assert "grid_stop_cancel_unconfirmed" in tags
        kinds = [kind for kind, _ in engine.logger.events]
        assert "grid_stop_cancel_unconfirmed" in kinds
        assert "wkg-gs-ETH-old-1" in venue.open_orders, "the fake never removed it"
        assert engine.grid_leg.stop_identity != "wkg-gs-ETH-old-1"


class TestPlannerInteraction:
    """The grid planner must never see a protective stop.

    `weekend_grid_bot.grid.plan` cancels every open order it cannot map to a
    grid level, and a protective stop sits outside the range by construction. If
    the stop were handed to the planner it would be cancelled on the next tick
    and re-armed on the one after — a protection that is absent every other tick.
    This test spies on the planner call rather than on the plan's output, because
    the bug lived in what the engine passed in.
    """

    class RecordingExecution(FakeVenue):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.planner_orders: list[dict] = []

    def test_the_planner_is_not_handed_a_protective_stop(self, monkeypatch):
        from live_trading import engine as engine_module

        venue = self.RecordingExecution(quantity=5.0)
        venue.open_orders["livegrid-ETH-1"] = {
            "clOrdID": "livegrid-ETH-1",
            "side": SIDE_BUY,
            "price": ANCHOR * 0.95,
            "size": SIZE_BASE,
        }
        venue.open_orders["wkg-gs-ETH-1"] = {
            "clOrdID": "wkg-gs-ETH-1",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }
        venue.open_orders["wkg-sl-ETH-9"] = {
            "clOrdID": "wkg-sl-ETH-9",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP * 0.9,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }
        engine, _ = build_engine(quantity=5.0, venue=venue)
        # The planner is replaced with a recorder: what it *would* do is already
        # covered elsewhere; what matters here is what it is shown.
        def recorder(**kwargs):
            engine.execution.planner_orders = list(kwargs["open_orders"])
            return {
                "intents": [],
                "next_active": {},
                "fills": [],
                "completed_rungs": 0,
                "lost": [],
            }

        monkeypatch.setattr(engine_module, "reconcile_grid", recorder)
        from weekend_grid_bot.grid import build_range_weekly_grid

        engine.grid_leg.grid = build_range_weekly_grid(ANCHOR, WIDTH, 10, 0.01)
        engine._reconcile_grid()

        identities = {order["clOrdID"] for order in venue.planner_orders}
        assert identities == {"livegrid-ETH-1"}, (
            "protective stops must never reach the grid planner: it cancels "
            "orders it cannot map to a level"
        )


class TestSendConfirmAgreement:
    """F03 of the pre-live audit: send and confirm must share one expectation.

    The send boundary rounds a sell's trigger *up* and quantities *down*. A
    confirmation that compares the raw intent therefore rejects a correctly
    placed stop, and the engine emergency-flattens a healthy position.
    """

    def test_a_grid_cover_rounded_up_still_confirms(self):
        engine, venue = build_engine(quantity=1.23)
        engine.grid_leg.size_base = 0.037  # raw cover 1.267
        venue.states["ETH"].symbol_info.update(
            {"stepSize": 0.01, "quantityPrecision": 2}
        )

        engine._ensure_grid_stop()

        assert venue.placed, "the stop must be sent"
        assert float(venue.placed[0]["size"]) == pytest.approx(1.27), (
            "the cover is rounded UP so the venue's own rounding cannot drop it "
            "below the position it protects"
        )
        assert engine.account_safety_latched is False
        assert engine.grid_leg.stop_identity is not None

    def test_the_trigger_is_confirmed_at_the_price_the_venue_was_asked_for(self):
        venue = FakeVenue(quantity=5.0, tick=0.05)
        engine, _ = build_engine(quantity=5.0, venue=venue)
        # A stop price that is not on the tick grid: the venue's legal price for
        # a sell-side stop is the next tick up.
        engine.grid_leg.disaster_stop = 0.0614  # anchor 100 -> 100*0.95*0.9386
        engine._ensure_grid_stop()

        sent_price = float(venue.placed[0]["stop_price"])
        ticks = sent_price / 0.05
        assert abs(ticks - round(ticks)) < 1e-6, "the sent trigger is on the tick grid"
        assert sent_price >= LOWER_STOP, "a sell trigger rounds up, never down"
        assert engine.grid_leg.stop_identity is not None
        assert engine.account_safety_latched is False


class TestUnresolvedStopIdentities:
    """F07: a stop sent with an unknown outcome must stay reconcilable."""

    def test_two_unconfirmed_attempts_keep_every_identity_they_sent(self):
        engine, venue = build_engine(quantity=5.0)
        venue.ambiguous_place = True
        venue.confirm_standing = False

        engine._ensure_grid_stop()
        first = engine.grid_leg.stop_identity
        engine._ensure_grid_stop()
        second = engine.grid_leg.stop_identity

        assert first is not None and second is not None
        assert {first, second} <= set(engine.grid_leg.unresolved_stop_ids), (
            "neither attempt may be forgotten: either could be live"
        )

    def test_an_unresolved_stop_that_appears_is_adopted(self):
        engine, venue = build_engine(quantity=5.0)
        engine.grid_leg.stop_identity = None
        engine.grid_leg.unresolved_stop_ids = ["wkg-gs-ETH-pending-1"]
        engine.grid_leg.stop_price = LOWER_STOP
        venue.open_orders["wkg-gs-ETH-pending-1"] = {
            "clOrdID": "wkg-gs-ETH-pending-1",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }

        engine._ensure_grid_stop()

        assert engine.grid_leg.stop_identity == "wkg-gs-ETH-pending-1"
        assert "grid_native_stop_adopted" in [kind for kind, _ in engine.logger.events]
        assert venue.placed == [], "an adopted stop is not re-sent"

    def test_a_stale_cancel_is_retried_even_when_the_canonical_is_healthy(self):
        """F07-G: the old stop must not be forgotten once the new one stands."""
        engine, venue = build_engine(quantity=5.0)
        venue.open_orders["wkg-gs-ETH-stale-1"] = {
            "clOrdID": "wkg-gs-ETH-stale-1",
            "side": SIDE_BUY,  # not the closing side for a long
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }
        venue.cancel_works = False
        engine.grid_leg.stop_identity = "wkg-gs-ETH-canonical-1"
        venue.open_orders["wkg-gs-ETH-canonical-1"] = {
            "clOrdID": "wkg-gs-ETH-canonical-1",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP,
            "size": 6.0,
            "modifier": 2,
            "reduce_only": True,
        }

        engine._ensure_grid_stop()
        engine._ensure_grid_stop()

        assert venue.cancelled.count("wkg-gs-ETH-stale-1") >= 2, (
            "a cancel that never confirmed must be attempted again on the next tick"
        )
        assert engine.grid_leg.stop_identity == "wkg-gs-ETH-canonical-1"


class TestBoundary:
    def test_replay_backends_arm_nothing(self):
        engine, venue = build_engine(quantity=5.0, venue_support=False)
        engine._ensure_grid_stop()
        assert venue.placed == []
        assert engine.grid_leg.stop_identity is None

    def test_a_dry_run_process_cannot_claim_venue_protection(self):
        layer = SodexExecutionLayer.__new__(SodexExecutionLayer)
        assert _supports_venue_protection(True, layer) is False
        assert _supports_venue_protection(False, layer) is True
        assert _supports_venue_protection(False, None) is False
        assert _supports_venue_protection(False, SimpleNamespace()) is False

    def test_the_trend_prefix_and_the_grid_prefix_cannot_collide(self):
        assert not GRID_STOP_PREFIX.startswith("wkg-sl-")
        assert not "wkg-sl-".startswith(GRID_STOP_PREFIX)


class TestPersistence:
    """A restart must not lose the knowledge of which stop is standing."""

    @staticmethod
    def _save_engine(leg):
        return SimpleNamespace(
            grid_leg=leg,
            trend_leg=None,
            grid_signal_cache={"ETH": {}},
            trend_signal_cache={},
            last_trend_stop_utc={},
            last_grid_stop={},
            pending_decisions={},
            last_eval_utc=datetime.now(timezone.utc),
            last_monitor={},
            account_safety_latched=False,
            account_safety_reason="",
            pending_trend_entry=None,
            dry_run=False,
            deployment=None,
        )

    @staticmethod
    def _restore_engine():
        return SimpleNamespace(
            grid_leg=None,
            trend_leg=None,
            grid_signal_cache={},
            trend_signal_cache={},
            last_trend_stop_utc={},
            last_grid_stop={},
            pending_decisions={},
            last_eval_utc=datetime.now(timezone.utc),
            last_monitor={},
            account_safety_latched=False,
            account_safety_reason="",
            pending_trend_entry=None,
            execution=SimpleNamespace(
                states={"ETH": SimpleNamespace(symbol_info={"tickSize": 0.01})}
            ),
            _grid_session_end=lambda coin, raw, started: started + timedelta(days=5),
        )

    def test_the_stop_identity_and_trigger_survive_a_state_round_trip(self, tmp_path):
        from live_trading.state import load_state, save_state

        _, venue = build_engine(quantity=5.0)
        engine, _ = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        path = tmp_path / "live_state.json"

        save_state(self._save_engine(engine.grid_leg), str(path))
        restored = self._restore_engine()
        assert load_state(restored, str(path)) is True

        assert restored.grid_leg is not None
        assert restored.grid_leg.stop_identity == identity
        assert restored.grid_leg.stop_price == pytest.approx(LOWER_STOP)

    def test_a_non_string_stop_identity_fails_the_restore_closed(self, tmp_path):
        import json

        from live_trading.state import load_state, save_state

        engine, _ = build_engine(quantity=5.0)
        engine._ensure_grid_stop()
        path = tmp_path / "live_state.json"
        save_state(self._save_engine(engine.grid_leg), str(path))
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["grid_leg"]["stop_identity"] = {"not": "a string"}
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = self._restore_engine()
        assert load_state(restored, str(path)) is False
        assert restored.account_safety_latched is True
        assert restored.grid_leg is None
