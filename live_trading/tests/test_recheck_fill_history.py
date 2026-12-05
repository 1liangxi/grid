"""Recheck 2026-09-18 (R1, R4): an unknown read must not become a write.

R1 鈥?`recent_trade_clord_ids` returns `None` when the query fails, and
`grid.plan` treated that as "this rung filled", so a failed read manufactured a
**non-reduce-only** replacement order from an unreconciled identity. The rule the
engine needs is the one this test file is named after: an unknown trade history
freezes the mutations that depend on it and preserves every identity.

R4 鈥?`exit_pending` was assigned *after* the cancel and flatten calls, so anything
that is not a return value (an unverifiable journal raising, a state-file I/O
error, the process dying between the two calls) jumped over the assignment and left
the leg running normally; the next tick then placed a top-up on a leg that had
already decided to close.
"""

from __future__ import annotations

import pytest

from live_trading.tests.test_grid_venue_stop import build_engine
from weekend_grid_bot.grid import build_absolute_grid, build_range_weekly_grid, plan
from weekend_grid_bot.sodex_client import SIDE_SELL, SodexApiError

PLANNER_KWARGS = dict(
    open_orders=[],
    prev_active={"acknowledged-buy": {"level_index": 1, "side": 1, "price": 100, "size": 1}},
    mid=100.5,
    anchor=101,
    size_base=1,
    mode="neutral",
    seeded=True,
    max_writes=8,
    lost_keys=set(),
)


def grid_engine(**kwargs):
    engine, venue = build_engine(**kwargs)
    engine._save_state = lambda: None
    engine.grid_leg.grid = build_range_weekly_grid(100, 0.1, 10, 0.01)
    return engine, venue


def placements(result):
    return [intent.order for intent in result["intents"] if intent.kind == "place"]


class TestPlannerTreatsUnknownAsUnknown:
    """`plan` is the shared planner; its `traded` argument is evidence only."""

    def test_a_failed_history_query_infers_no_fill_and_places_nothing(self):
        grid = build_absolute_grid(99, 103, 5, tick=1)
        result = plan(grid=grid, traded=None, **PLANNER_KWARGS)

        assert result["fills"] == [], "a failed read is not a fill"
        assert placements(result) == [], "no replacement may be manufactured"
        assert "acknowledged-buy" in result["next_active"], (
            "the identity is preserved so a delayed snapshot cannot lose it"
        )

    def test_a_definitively_empty_history_also_preserves_the_identity(self):
        grid = build_absolute_grid(99, 103, 5, tick=1)
        result = plan(grid=grid, traded=set(), **PLANNER_KWARGS)

        assert result["fills"] == []
        assert placements(result) == []
        assert "acknowledged-buy" in result["next_active"]

    def test_a_reported_fill_still_replaces_the_rung(self):
        """The control: knowledge is still acted on, so the fix is not a blanket ban."""
        grid = build_absolute_grid(99, 103, 5, tick=1)
        result = plan(grid=grid, traded={"acknowledged-buy"}, **PLANNER_KWARGS)

        assert len(result["fills"]) == 1
        assert placements(result), "a fill must produce its replacement rung"


class TestEngineFreezesPlacementsOnAnUnreadableHistory:
    def _leg_with_open_identity(self, engine, venue, *, level=7):
        leg = engine.grid_leg
        leg.seeded = True
        leg.prev_active = {
            "filled-sell": {
                "side": SIDE_SELL,
                "level_index": level,
                "price": leg.grid.levels[level],
                "size": 1,
            }
        }
        return leg

    def test_an_unreadable_history_places_nothing_and_keeps_identity(self):
        engine, venue = grid_engine(quantity=-1)
        leg = self._leg_with_open_identity(engine, venue)
        venue.states["ETH"].client.recent_trade_clord_ids = lambda limit: None

        engine._reconcile_grid()

        assert venue.grid_writes == [], (
            "a failed trade-history read may not produce a signed write"
        )
        assert "filled-sell" in leg.prev_active, "the identity is preserved"
        kinds = [kind for kind, _ in engine.logger.events]
        assert "grid_placements_frozen" in kinds, (
            "the freeze must be visible, not merely quiet"
        )

    def test_a_reported_fill_is_still_acted_on(self):
        """The control: with the venue reporting the fill, the rung is replaced."""
        engine, venue = grid_engine(quantity=-1)
        self._leg_with_open_identity(engine, venue)
        venue.traded = {"filled-sell"}

        engine._reconcile_grid()

        assert venue.grid_writes, "a confirmed fill must be replaced"


class TestExitIntentSurvivesAnException:
    def _leg_ready_to_exit(self, engine, venue):
        leg = engine.grid_leg
        leg.seeded = True
        leg.prev_active = {
            "filled-sell": {
                "side": SIDE_SELL,
                "level_index": 7,
                "price": leg.grid.levels[7],
                "size": 1,
            }
        }
        venue.traded = {"filled-sell"}
        return leg

    def test_exit_pending_is_durable_before_the_first_external_call(self):
        engine, venue = grid_engine(quantity=-1)
        leg = self._leg_ready_to_exit(engine, venue)
        saves: list[str] = []
        engine._save_state = lambda: saves.append("save")

        def query_error(*args, **kwargs):
            raise SodexApiError("synthetic cancel query failed")

        venue.cancel_and_confirm_open_orders = query_error

        with pytest.raises(SodexApiError):
            engine._stop_grid("disaster_stop", stop_price=113)

        assert leg.exit_pending is True, "the exit intent must survive the exception"
        assert leg.exit_reason == "disaster_stop"
        assert saves, "the intent is persisted, not only set in memory"
        assert engine.grid_leg is not None

    def test_a_leg_with_a_survived_exit_intent_places_nothing(self):
        """The recheck's state: exception on the exit helper, then a normal tick."""
        engine, venue = grid_engine(quantity=-1)
        self._leg_ready_to_exit(engine, venue)
        engine._save_state = lambda: None

        def query_error(*args, **kwargs):
            raise SodexApiError("synthetic cancel query failed")

        venue.cancel_and_confirm_open_orders = query_error
        with pytest.raises(SodexApiError):
            engine._stop_grid("disaster_stop", stop_price=113)

        # The venue recovers, but the leg is still mid-exit.
        venue.cancel_and_confirm_open_orders = lambda *args, **kwargs: False
        engine._reconcile_grid()

        assert venue.grid_writes == [], (
            "an exit that has been requested may not place new grid orders"
        )

    def test_the_intent_round_trips_through_the_state_document(self, tmp_path):
        """A process that dies between the two calls must resume the exit."""
        from live_trading.state import load_state, save_state
        from live_trading.tests.test_grid_venue_stop import TestPersistence

        engine, venue = grid_engine(quantity=-1)
        leg = self._leg_ready_to_exit(engine, venue)
        leg.exit_pending = True
        leg.exit_reason = "disaster_stop"
        path = tmp_path / "live_state.json"

        save_state(TestPersistence._save_engine(leg), str(path))
        restored = TestPersistence._restore_engine()
        assert load_state(restored, str(path)) is True

        assert restored.grid_leg.exit_pending is True
        assert restored.grid_leg.exit_reason == "disaster_stop"
