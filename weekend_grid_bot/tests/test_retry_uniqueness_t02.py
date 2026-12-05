from __future__ import annotations

from types import SimpleNamespace

from weekend_grid_bot import grid as gridmod
from weekend_grid_bot.bot import WeekendGridBot
from weekend_grid_bot.sodex_client import SIDE_SELL


def test_planner_marker_and_legacy_retry_queue_emit_one_replacement() -> None:
    """The T02 two-source retry shape must cross one uniqueness boundary."""
    grid = gridmod.build_absolute_grid(95.0, 105.0, 10, tick=0.01)
    target = 4
    marker = {
        "_replacement_pending": True,
        "_target_level_index": target,
        "level_index": None,
        "side": SIDE_SELL,
        "price": grid.levels[target],
        "size": 1.0,
        "reduce_only": False,
    }
    planned = gridmod.plan(
        open_orders=[],
        prev_active={f"replace-pending:{SIDE_SELL}:{target}": marker},
        grid=grid,
        mid=100.0,
        anchor=100.0,
        size_base=1.0,
        mode="neutral",
        skip_band=0.25,
        seeded=True,
        max_writes=10,
        traded=set(),
        lost_keys=set(),
    )
    planner_places = [
        intent for intent in planned["intents"]
        if intent.kind == "place" and intent.order
    ]
    assert len(planner_places) == 1
    assert planner_places[0].order.get("_replacement_retry") is True

    bot = WeekendGridBot.__new__(WeekendGridBot)
    bot.cfg = SimpleNamespace(retry_gap_ms=60_000)
    retry_queue = [
        {
            "level_index": target,
            "side": SIDE_SELL,
            "price": grid.levels[target],
            "size": 1.0,
            "reduce_only": False,
            "attempts": 1,
            "last_attempt_ms": 1_000,
        }
    ]
    legacy_places = bot._pending_retry_intents(
        retry_queue,
        now_ms=62_000,
        max_writes=10,
    )
    assert len(legacy_places) == 1

    kept, extra_cancels, frozen, next_active, locked = gridmod.lockdown_filter(
        planner_places + legacy_places,
        open_orders=[],
        next_active=planned["next_active"],
        pos_signed=0.0,
        lock_levels=10,
        size_base=1.0,
    )

    assert extra_cancels == []
    assert frozen == {}
    assert next_active == planned["next_active"]
    assert locked == (False, False)
    assert len(kept) == 1
    assert kept[0].order is not None
    assert kept[0].order["level_index"] == target
    assert kept[0].order["side"] == SIDE_SELL
    # Planner intent arrives first and remains authoritative.
    assert kept[0].order.get("_replacement_retry") is True
