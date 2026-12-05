"""Recheck 2026-09-18 (R2, R3, R5): the grid stop's own state machine.

The previous audit's P1 fixes armed a venue-side stop, adopted delayed ones and
ended the session on a fill. The recheck found three ways the *state machine* around
it still loses protection, all in `_ensure_grid_stop`:

* **R2** — a stop that had already flattened the position was checked *after* the
  flat branch had cleared the identity and returned, so a real disaster stop became
  an ordinary session end: the grid stayed alive, its remaining rungs could re-open
  the position, and nothing recorded that protection had fired;
* **R3** — a stop whose confirmation came back UNKNOWN is both `stop_identity` and
  unresolved. On the next tick, when it became visible, adoption required
  `stop_identity is None`, so the engine cancelled its own canonical stop as
  `unresolved_superseded` and then kept using the pre-cancel snapshot — the
  position ended up with no stop at all and only one protective order ever sent;
* **R5** — every round with an unknown outcome minted a fresh identity, so one lost
  acknowledgement became an unbounded pile of unconfirmed stops.

These tests pin the fixed states, including the partial-fill and full-fill endings
the recheck asked for.
"""

from __future__ import annotations

import pytest

from live_trading.engine import (
    GRID_STOP_PREFIX,
    STOP_UNRESOLVED_MAX_IDS,
    STOP_UNRESOLVED_MAX_REPLACEMENTS,
    STOP_UNRESOLVED_OBSERVATION_BUDGET,
)
from live_trading.tests.test_grid_venue_stop import (
    LOWER_STOP,
    SIDE_BUY,
    SIDE_SELL,
    build_engine,
    stop_orders,
)
from weekend_grid_bot.sodex_client import SodexApiError


def resting_grid_order(venue, identity="livegrid-resting", *, side=SIDE_BUY, price=95.0):
    """A plain grid rung: not reduce-only, so it can deepen the position."""
    venue.open_orders[identity] = {
        "clOrdID": identity,
        "orderID": 77,
        "side": side,
        "price": price,
        "size": 1.0,
        "reduce_only": False,
    }
    return venue.open_orders[identity]


def event_kinds(engine):
    return [kind for kind, _ in engine.logger.events]


class TestR2FilledStopOnFlatInventory:
    """A triggered stop is not an ordinary session end."""

    def test_a_fully_filled_stop_ends_the_session_and_pulls_the_book(self):
        engine, venue = build_engine(quantity=0.0, armed_identity="wkg-gs-ETH-fired")
        venue.history["wkg-gs-ETH-fired"] = {"status": "FILLED", "executed_qty": 5}
        resting_grid_order(venue)

        engine._ensure_grid_stop()

        assert "grid_native_stop_filled" in event_kinds(engine)
        assert engine.last_grid_stop, "a fired stop must be recorded as the session ending"
        assert engine.grid_leg is None, "the session is over; the grid must not keep running"
        assert "livegrid-resting" not in venue.open_orders, (
            "remaining rungs could re-open the position after the stop flattened it"
        )

    def test_a_partially_filled_stop_that_is_gone_also_ends_the_session(self):
        """Partial fill, remaining inventory: the stop fired, the session ends."""
        engine, venue = build_engine(quantity=3.0, armed_identity="wkg-gs-ETH-partial")
        venue.history["wkg-gs-ETH-partial"] = {"status": "PARTIALLY_FILLED", "executed_qty": 2}

        engine._ensure_grid_stop()

        assert "grid_native_stop_filled" in event_kinds(engine)
        assert engine.last_grid_stop
        assert engine.grid_leg is None

    def test_a_partially_filled_stop_still_standing_keeps_protection(self):
        """The stop did not finish: the leg keeps a verified stop instead of ending."""
        engine, venue = build_engine(quantity=3.0, armed_identity="wkg-gs-ETH-live")
        venue.history["wkg-gs-ETH-live"] = {"status": "PARTIALLY_FILLED", "executed_qty": 2}
        venue.open_orders["wkg-gs-ETH-live"] = {
            "clOrdID": "wkg-gs-ETH-live",
            "side": SIDE_SELL,
            "stop_price": LOWER_STOP,
            "size": 4.0,
            "modifier": 2,
            "reduce_only": True,
        }

        engine._ensure_grid_stop()

        assert engine.grid_leg is not None, "a standing stop is not a session end"
        assert not engine.last_grid_stop
        assert stop_orders(venue), "protection must still be standing"

    def test_unreadable_history_on_flat_inventory_latches_instead_of_clearing(self):
        """R2 + R1 shape: an unreadable read is not evidence of anything."""
        engine, venue = build_engine(quantity=0.0, armed_identity="wkg-gs-ETH-unknown")

        def unreadable(cl_ord_id):
            raise SodexApiError("history unavailable")

        venue.states["ETH"].client.order_history_by_clord_id = unreadable
        resting_grid_order(venue)

        engine._ensure_grid_stop()

        assert engine.grid_leg is not None, "the session is not ended on an unreadable answer"
        assert engine.grid_leg.stop_identity == "wkg-gs-ETH-unknown", (
            "the identity is kept so the next tick can ask again"
        )
        assert engine.account_safety_latched is True
        assert "grid_stop_unprotected" in event_kinds(engine)


class TestR3DelayedConfirmation:
    """Our own stop, confirmed late, must be adopted — not superseded."""

    def test_a_delayed_confirmation_adopts_the_same_identity(self):
        engine, venue = build_engine(quantity=5.0)
        venue.fail_confirm = True

        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        assert identity in venue.open_orders
        assert identity in engine.grid_leg.unresolved_stop_ids

        venue.fail_confirm = False
        engine._ensure_grid_stop()

        assert identity not in venue.cancelled, "the engine cancelled its own stop"
        assert identity in venue.open_orders
        assert engine.grid_leg.stop_identity == identity
        assert len(venue.placed) == 1, "no replacement was needed"
        assert "grid_native_stop_adopted" in event_kinds(engine)
        assert identity not in engine.grid_leg.unresolved_stop_ids

    def test_protection_is_never_absent_after_a_delayed_confirmation(self):
        """The whole point: after the second tick a stop is standing and confirmed."""
        engine, venue = build_engine(quantity=5.0)
        venue.fail_confirm = True
        engine._ensure_grid_stop()
        venue.fail_confirm = False
        engine._ensure_grid_stop()

        assert len(stop_orders(venue)) == 1
        assert engine.grid_leg.stop_identity in venue.open_orders

    def test_an_own_stop_that_no_longer_fits_is_replaced_before_the_old_one_goes(self):
        """Make-before-break: the replacement is confirmed before the old stop is cut."""
        engine, venue = build_engine(quantity=5.0)
        venue.fail_confirm = True
        engine._ensure_grid_stop()
        old = engine.grid_leg.stop_identity
        venue.fail_confirm = False
        # The visible stop no longer protects this inventory: wrong trigger.
        venue.open_orders[old]["stop_price"] = LOWER_STOP * 0.5

        engine._ensure_grid_stop()

        new = engine.grid_leg.stop_identity
        assert new != old
        assert new in venue.open_orders, "the replacement must be standing"
        assert old in venue.cancelled, "the unusable stop is cleaned up afterwards"
        assert len(stop_orders(venue)) == 1


class TestR5UnresolvedLifecycle:
    """Unknown outcomes are observed, bounded and escalated — never multiplied."""

    def test_two_ticks_with_an_ambiguous_placement_send_one_stop(self):
        engine, venue = build_engine(quantity=5.0)
        venue.ambiguous_place = True

        engine._ensure_grid_stop()
        engine._ensure_grid_stop()

        assert len(venue.placed) == 1, "an unresolved identity must not be replaced blindly"
        assert len(engine.grid_leg.unresolved_stop_ids) == 1
        assert engine.account_safety_latched is True

    def test_the_replacement_only_comes_after_the_observation_budget(self):
        engine, venue = build_engine(quantity=5.0)
        venue.ambiguous_place = True
        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        assert len(venue.placed) == 1

        # Every observation inside the budget asks again instead of sending.
        for _ in range(STOP_UNRESOLVED_OBSERVATION_BUDGET - 2):
            engine._ensure_grid_stop()
        assert len(venue.placed) == 1, "still inside the budget"
        assert engine.grid_leg.stop_unresolved_attempts[identity] >= 1

        engine._ensure_grid_stop()  # budget spent
        assert len(venue.placed) == 2, "one bounded replacement, not an unbounded pile"
        assert "grid_stop_unresolved_replaced" in event_kinds(engine)
        assert identity in engine.grid_leg.unresolved_stop_ids, (
            "the old identity stays tracked until the venue says what happened to it"
        )

    def test_the_identity_pile_is_capped_and_then_latched(self):
        engine, venue = build_engine(quantity=5.0)
        venue.ambiguous_place = True
        for _ in range(STOP_UNRESOLVED_OBSERVATION_BUDGET * 8):
            engine._ensure_grid_stop()
            if "grid_stop_unresolved_overflow" in event_kinds(engine):
                break

        assert "grid_stop_unresolved_overflow" in event_kinds(engine), (
            "running out of identities must be loud, not silent"
        )
        assert len(engine.grid_leg.unresolved_stop_ids) <= STOP_UNRESOLVED_MAX_IDS
        assert len(venue.placed) <= 1 + STOP_UNRESOLVED_MAX_REPLACEMENTS, (
            "the engine may not keep sending signed writes once the cap is reached"
        )
        assert engine.account_safety_latched is True

    def test_a_confirmed_stop_resets_the_replacement_budget(self):
        engine, venue = build_engine(quantity=5.0)
        engine.grid_leg.stop_unresolved_replacements = 2

        engine._ensure_grid_stop()

        assert engine.grid_leg.stop_identity in venue.open_orders
        assert engine.grid_leg.stop_unresolved_replacements == 0

    def test_a_terminal_cancellation_allows_a_clean_replacement(self):
        """A cancelled/rejected identity is a definite answer: replace at once."""
        engine, venue = build_engine(quantity=5.0, armed_identity="wkg-gs-ETH-cancelled")
        venue.history["wkg-gs-ETH-cancelled"] = {"status": "CANCELED", "executed_qty": 0}
        engine.grid_leg.unresolved_stop_ids = ["wkg-gs-ETH-cancelled"]

        engine._ensure_grid_stop()

        assert "grid_native_stop_missing" in event_kinds(engine)
        assert len(venue.placed) == 1
        assert engine.grid_leg.stop_identity != "wkg-gs-ETH-cancelled"
        assert engine.grid_leg.stop_identity in venue.open_orders

    def test_an_adopted_identity_is_recorded_as_confirmed(self):
        """Zero pending observations: a later disappearance is a definite answer."""
        engine, venue = build_engine(quantity=5.0)
        venue.fail_confirm = True
        engine._ensure_grid_stop()
        identity = engine.grid_leg.stop_identity
        assert engine.grid_leg.stop_unresolved_attempts[identity] >= 1
        venue.fail_confirm = False
        engine._ensure_grid_stop()

        assert engine.grid_leg.stop_unresolved_attempts[identity] == 0


class TestStateRoundTrip:
    """The retry budget must survive a restart, or a crash loop resets it."""

    def test_attempts_round_trip_through_the_state_document(self, tmp_path):
        from live_trading.state import load_state, save_state
        from live_trading.tests.test_grid_venue_stop import TestPersistence

        engine, _venue = build_engine(quantity=5.0)
        engine.grid_leg.stop_unresolved_attempts = {"wkg-gs-ETH-x": 2}
        engine.grid_leg.unresolved_stop_ids = ["wkg-gs-ETH-x"]
        path = tmp_path / "live_state.json"

        save_state(TestPersistence._save_engine(engine.grid_leg), str(path))
        restored = TestPersistence._restore_engine()
        assert load_state(restored, str(path)) is True

        assert restored.grid_leg is not None
        assert restored.grid_leg.stop_unresolved_attempts == {"wkg-gs-ETH-x": 2}
        assert restored.grid_leg.unresolved_stop_ids == ["wkg-gs-ETH-x"]

    def test_a_non_integer_attempt_budget_fails_the_restore_closed(self, tmp_path):
        import json

        from live_trading.state import load_state, save_state
        from live_trading.tests.test_grid_venue_stop import TestPersistence

        engine, _venue = build_engine(quantity=5.0)
        path = tmp_path / "live_state.json"
        save_state(TestPersistence._save_engine(engine.grid_leg), str(path))
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["grid_leg"]["stop_unresolved_attempts"] = {"wkg-gs-ETH-x": "many"}
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = TestPersistence._restore_engine()
        assert load_state(restored, str(path)) is False
        assert restored.account_safety_latched is True
