from __future__ import annotations

import pytest

from weekend_grid_bot import grid as g
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


@pytest.mark.parametrize(
    ("filled_side", "position_qty", "expected_side", "expected_reduce_only"),
    [
        (SIDE_BUY, 0.002, SIDE_SELL, True),
        (SIDE_BUY, -0.002, SIDE_SELL, False),
        (SIDE_BUY, 0.0, SIDE_SELL, False),
        (SIDE_SELL, -0.002, SIDE_BUY, True),
        (SIDE_SELL, 0.002, SIDE_BUY, False),
        (SIDE_SELL, 0.0, SIDE_BUY, False),
    ],
)
def test_neutral_replacement_reduce_only_tracks_current_net_position(
    filled_side: int,
    position_qty: float,
    expected_side: int,
    expected_reduce_only: bool,
) -> None:
    built = g.build_grid(63000, 0.03, 21)

    replacement = g.replacement_for(
        filled_side,
        8,
        built,
        mode="neutral",
        position_qty=position_qty,
    )

    assert replacement is not None
    assert replacement.side == expected_side
    assert replacement.reduce_only is expected_reduce_only


@pytest.mark.parametrize(
    ("mode", "filled_side", "position_qty", "expected_side"),
    [
        ("long", SIDE_BUY, -0.002, SIDE_SELL),
        ("short", SIDE_SELL, 0.002, SIDE_BUY),
    ],
)
def test_directional_mode_replacement_semantics_stay_reduce_only(
    mode: str,
    filled_side: int,
    position_qty: float,
    expected_side: int,
) -> None:
    built = g.build_grid(63000, 0.03, 21)

    replacement = g.replacement_for(
        filled_side,
        8,
        built,
        mode=mode,
        position_qty=position_qty,
    )

    assert replacement is not None
    assert replacement.side == expected_side
    assert replacement.reduce_only is True


@pytest.mark.parametrize(
    ("filled_side", "position_qty", "expected_side"),
    [
        (SIDE_BUY, 0.002, SIDE_SELL),
        (SIDE_SELL, -0.002, SIDE_BUY),
    ],
)
def test_plan_passes_current_position_to_neutral_replacement(
    filled_side: int,
    position_qty: float,
    expected_side: int,
) -> None:
    built = g.build_grid(63000, 0.03, 21)
    level_index = 8
    level = built.levels[level_index]
    previous = {
        "filled-order": {
            "level_index": level_index,
            "side": filled_side,
            "price": level,
            "size": 0.002,
        }
    }

    result = g.plan(
        open_orders=[],
        prev_active=previous,
        grid=built,
        mid=63000,
        anchor=63000,
        size_base=0.002,
        mode="neutral",
        seeded=True,
        position_qty=position_qty,
        # The venue reports this identity as filled. Omitting the argument is not
        # evidence of a fill any more: an unreadable trade history now preserves the
        # identity and freezes placements (recheck finding R1).
        traded={"filled-order"},
    )

    placed = [intent for intent in result["intents"] if intent.kind == "place"]
    assert len(placed) == 1
    assert placed[0].order is not None
    assert placed[0].order["side"] == expected_side
    assert placed[0].order["reduce_only"] is True
