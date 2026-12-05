"""Grid engine unit tests: build / seed / replacement / reconciliation / risk."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from weekend_grid_bot import grid as g  # noqa: E402
from weekend_grid_bot import risk as r  # noqa: E402
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL  # noqa: E402


def test_build_grid():
    built = g.build_grid(63000, 0.03, 21)
    assert len(built.levels) == 21
    assert all(isinstance(l, int) for l in built.levels)
    assert built.lower <= 63000 * 1.03 + 1 and built.upper >= 63000 * 0.97 - 1
    assert built.lower >= 63000 * 0.97 - 1 and built.upper <= 63000 * 1.03 + 1
    assert 0.0025 < built.spacing / 63000 < 0.0035
    # tick rounding: levels sorted ascending, distinct
    assert built.levels == sorted(set(built.levels))


def test_build_absolute_grid():
    built = g.build_absolute_grid(61000, 63000, 21)
    assert len(built.levels) == 21
    assert built.lower == 61000 and built.upper == 63000
    assert all(61000 <= lvl <= 63000 for lvl in built.levels)
    assert built.levels == sorted(set(built.levels))
    assert abs(built.spacing - (63000 - 61000) / 20) < 1.5


def test_build_absolute_grid_quantization_collapse_has_specific_value_error():
    with pytest.raises(g.GridQuantizationError) as exc_info:
        g.build_absolute_grid(19.9, 20.1, 10, tick=1.0)
    assert isinstance(exc_info.value, ValueError)
    assert str(exc_info.value) == "取整后网格层数不足"


def test_build_absolute_grid_invalid_level_count_remains_plain_value_error():
    with pytest.raises(ValueError) as exc_info:
        g.build_absolute_grid(19.0, 21.0, 2, tick=1.0)
    assert not isinstance(exc_info.value, g.GridQuantizationError)
    assert str(exc_info.value) == "grid_levels 必须 >= 3"


def test_build_absolute_grid_matches_percent_conversion():
    # 61000~63000 converted to ±pct around 62000 should yield the same grid
    pct = (63000 - 61000) / (2 * 62000)
    rel = g.build_grid(62000, pct, 21)
    abs_ = g.build_absolute_grid(61000, 63000, 21)
    assert rel.levels == abs_.levels


def test_build_absolute_grid_rejects_bad_bounds():
    try:
        g.build_absolute_grid(63000, 61000, 21)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for lower >= upper")


def test_missing_level_indices():
    grid = g.build_absolute_grid(62000, 63570, 20)
    mid = (62000 + 63570) / 2
    # entry 62496: missing = lower-half levels above price+skip band (62578/62661/62744)
    missing = g.missing_level_indices(grid.levels, 62496, mid, 0.25, grid.spacing)
    assert len(missing) == 3
    assert [grid.levels[i] for i in missing] == [62578, 62661, 62744]
    # entry at mid: nothing missing
    assert g.missing_level_indices(grid.levels, mid, mid, 0.25, grid.spacing) == []
    # entry below the band: the whole lower half is missing
    assert len(g.missing_level_indices(grid.levels, 61900, mid, 0.25, grid.spacing)) == 10


def _fm():
    return {"clOrdID": "f1", "levels": [7, 8, 9], "price": 62486, "size": 0.00024}


def test_resolve_fill_missing_pending():
    orders = [{"clOrdID": "x", "price": 62000}, {"clOrdID": "f1", "price": 62486}]
    filtered, extra, nxt = g.resolve_fill_missing(_fm(), orders, 0.0)
    assert [o["clOrdID"] for o in filtered] == ["x"]
    assert extra == {} and nxt == _fm()


def test_resolve_fill_missing_filled():
    orders = [{"clOrdID": "x", "price": 62000}]
    filtered, extra, nxt = g.resolve_fill_missing(_fm(), orders, 0.00072)
    assert nxt is None and len(extra) == 3
    assert all(v["side"] == SIDE_BUY and v["price"] == 62486 for v in extra.values())
    assert {v["level_index"] for v in extra.values()} == {7, 8, 9}


def test_resolve_fill_missing_lost_without_position():
    filtered, extra, nxt = g.resolve_fill_missing(_fm(), [{"clOrdID": "x"}], 0.0)
    assert nxt is None and extra == {}


def test_seed_orders_long_mode():
    built = g.build_grid(63000, 0.03, 21)
    seeds = g.seed_orders(built, 63000, mode="long", skip_band=0.25)
    assert all(s.side == SIDE_BUY for s in seeds)
    assert all(s.price < 63000 for s in seeds)
    assert all(not s.reduce_only for s in seeds)
    assert len(seeds) >= 8  # ~10 levels below anchor, some skipped near price


def test_seed_orders_neutral_mode():
    built = g.build_grid(63000, 0.03, 21)
    seeds = g.seed_orders(built, 63000, mode="neutral", skip_band=0.25)
    buys = [s for s in seeds if s.side == SIDE_BUY]
    sells = [s for s in seeds if s.side == SIDE_SELL]
    assert buys and sells
    assert all(not s.reduce_only for s in seeds)  # neutral: both sides may open
    assert all(s.price < 63000 for s in buys)
    assert all(s.price > 63000 for s in sells)
    # buy fill -> sell at upper neighbour, still openable (not reduceOnly)
    repl = g.replacement_for(SIDE_BUY, 5, built, mode="neutral")
    assert repl is not None and repl.side == SIDE_SELL and not repl.reduce_only
    # sell fill -> buy at lower neighbour, openable
    repl2 = g.replacement_for(SIDE_SELL, 5, built, mode="neutral")
    assert repl2 is not None and repl2.side == SIDE_BUY and not repl2.reduce_only


def test_replacement():
    built = g.build_grid(63000, 0.03, 21)
    # buy fill at level 5 -> sell at level 6, reduce-only
    repl = g.replacement_for(SIDE_BUY, 5, built, mode="long")
    assert repl is not None
    assert repl.side == SIDE_SELL and repl.reduce_only
    assert repl.level_index == 6
    # sell fill at level 5 -> buy at level 4
    repl2 = g.replacement_for(SIDE_SELL, 5, built, mode="long")
    assert repl2 is not None
    assert repl2.side == SIDE_BUY and repl2.level_index == 4
    # top level buy fill -> None
    assert g.replacement_for(SIDE_BUY, len(built.levels) - 1, built) is None


def _order(oid, cl, side, price, size=1.0):
    return {"orderID": oid, "clOrdID": cl, "side": side, "price": price, "size": size}


def test_plan_seed():
    built = g.build_grid(63000, 0.03, 21)
    out = g.plan(
        open_orders=[],
        prev_active={},
        grid=built,
        mid=63000,
        size_base=0.002,
        seeded=False,
    )
    assert len(out["intents"]) >= 8
    assert all(i.kind == "place" for i in out["intents"])
    assert out["fills"] == [] and out["completed_rungs"] == 0


def test_plan_detects_fill_and_places_replacement():
    """Fill detection needs evidence: the venue reports the identity as filled.

    `traded` used to default to `None`, which the planner read as "assume every
    missing identity filled". An unreadable history is not evidence of a fill, so
    the call now says what the venue reported (recheck finding R1).
    """
    built = g.build_grid(63000, 0.03, 21)
    lvl = built.levels[8]
    prev = {"b1": {"level_index": 8, "side": SIDE_BUY, "price": lvl, "size": 0.002}}
    out = g.plan(
        open_orders=[],
        prev_active=prev,
        grid=built,
        mid=62900,
        size_base=0.002,
        seeded=True,
        traded={"b1"},
    )
    assert len(out["fills"]) == 1
    assert out["completed_rungs"] == 0  # 买单成交只是半程，卖出才算一次往返
    placed = [i for i in out["intents"] if i.kind == "place"]
    assert len(placed) == 1
    assert placed[0].order["side"] == SIDE_SELL
    assert placed[0].order["reduce_only"]
    assert placed[0].order["level_index"] == 9


def test_plan_sell_fill_counts_rung():
    built = g.build_grid(63000, 0.03, 21)
    lvl = built.levels[9]
    prev = {"s1": {"level_index": 9, "side": SIDE_SELL, "price": lvl, "size": 0.002}}
    out = g.plan(
        open_orders=[],
        prev_active=prev,
        grid=built,
        mid=63100,
        anchor=63000,
        size_base=0.002,
        seeded=True,
        traded={"s1"},
    )
    assert out["completed_rungs"] == 1
    placed = [i for i in out["intents"] if i.kind == "place"]
    assert placed[0].order["side"] == SIDE_BUY  # 卖成交 → 下邻补买


def test_plan_traded_order_is_fill():
    """成交明细里有 clOrdID -> 消失=成交，补对侧单。"""
    built = g.build_grid(63000, 0.03, 21)
    lvl = built.levels[9]
    prev = {"s1": {"level_index": 9, "side": SIDE_SELL, "price": lvl, "size": 0.002}}
    out = g.plan(
        open_orders=[],
        prev_active=prev,
        grid=built,
        mid=63100,
        anchor=63000,
        size_base=0.002,
        seeded=True,
        traded={"s1"},
    )
    assert len(out["fills"]) == 1
    assert out["lost"] == []
    placed = [i for i in out["intents"] if i.kind == "place"]
    assert len(placed) == 1
    assert placed[0].order["side"] == SIDE_BUY


def test_plan_untraded_disappearance_is_lost():
    """成交明细里没有 clOrdID 但已确认丢单（lost_keys）-> 进 lost，不补对侧单。"""
    built = g.build_grid(63000, 0.03, 21)
    lvl = built.levels[9]
    prev = {"s1": {"level_index": 9, "side": SIDE_SELL, "price": lvl, "size": 0.002}}
    out = g.plan(
        open_orders=[],
        prev_active=prev,
        grid=built,
        mid=63100,
        anchor=63000,
        size_base=0.002,
        seeded=True,
        traded=set(),
        lost_keys={"s1"},
    )
    assert out["fills"] == []
    assert len(out["lost"]) == 1
    assert out["lost"][0]["level_index"] == 9
    assert out["lost"][0]["side"] == SIDE_SELL
    assert all(i.kind != "place" for i in out["intents"])
    assert out["completed_rungs"] == 0


def test_plan_untraded_unconfirmed_not_lost():
    """成交明细未确认、也未达到丢单阈值 -> 既不补对侧单也不丢单（调用方挂起跟踪）。"""
    built = g.build_grid(63000, 0.03, 21)
    lvl = built.levels[9]
    prev = {"s1": {"level_index": 9, "side": SIDE_SELL, "price": lvl, "size": 0.002}}
    out = g.plan(
        open_orders=[],
        prev_active=prev,
        grid=built,
        mid=63100,
        anchor=63000,
        size_base=0.002,
        seeded=True,
        traded=set(),
    )
    assert out["fills"] == []
    assert out["lost"] == []
    assert all(i.kind != "place" for i in out["intents"])


def test_plan_synthetic_fill_key_always_fill():
    """fill-* 合成键（补层单）不走成交明细判别，保持按成交处理。"""
    built = g.build_grid(63000, 0.03, 21)
    lvl = built.levels[8]
    prev = {"fill-8": {"level_index": 8, "side": SIDE_BUY, "price": lvl, "size": 0.002}}
    out = g.plan(
        open_orders=[],
        prev_active=prev,
        grid=built,
        mid=62900,
        size_base=0.002,
        seeded=True,
        traded=set(),
    )
    assert len(out["fills"]) == 1
    assert out["lost"] == []
    placed = [i for i in out["intents"] if i.kind == "place"]
    assert len(placed) == 1
    assert placed[0].order["side"] == SIDE_SELL


def test_plan_reseed_uses_anchor_not_mid():
    """运行中（seeded=True）绝不补单，即使价格漂移也不在锚点上方加买单。"""
    built = g.build_grid(63000, 0.03, 21)
    # 初始铺单：锚点下方（skipBand 外）10 张买单
    seeds = g.seed_orders(built, 63000, mode="long", skip_band=0.25)
    assert all(s.price < 63000 for s in seeds)
    # mid 漂到 63400，且无任何成交：不应产生任何补单意图
    out = g.plan(
        open_orders=[],
        prev_active={},
        grid=built,
        mid=63400,
        anchor=63000,
        size_base=0.002,
        seeded=True,
    )
    assert out["intents"] == []


def test_plan_seed_only_when_not_seeded():
    built = g.build_grid(63000, 0.03, 21)
    out = g.plan(
        open_orders=[],
        prev_active={},
        grid=built,
        mid=63000,
        anchor=63000,
        size_base=0.002,
        seeded=False,
    )
    placed = [i.order for i in out["intents"] if i.kind == "place"]
    assert len(placed) >= 8
    assert all(o["side"] == SIDE_BUY and o["price"] < 63000 for o in placed)


def test_plan_cancels_orphan_and_duplicate():
    built = g.build_grid(63000, 0.03, 21)
    lvl = built.levels[10]
    open_orders = [
        _order("o1", "c1", SIDE_BUY, lvl),
        _order("o2", "c2", SIDE_BUY, lvl),  # duplicate slot
        _order("o3", "c3", SIDE_BUY, 12345),  # off-grid price
    ]
    prev = {"c1": {"level_index": 10, "side": SIDE_BUY, "price": lvl, "size": 1.0}}
    out = g.plan(
        open_orders=open_orders,
        prev_active=prev,
        grid=built,
        mid=63000,
        size_base=1.0,
        seeded=True,
    )
    cancels = [i.order_id for i in out["intents"] if i.kind == "cancel"]
    assert "o2" in cancels and "o3" in cancels
    assert out["fills"] == []  # c1 still present


def test_plan_max_writes():
    built = g.build_grid(63000, 0.03, 21)
    prev = {
        f"b{i}": {"level_index": i, "side": SIDE_BUY, "price": built.levels[i], "size": 1.0}
        for i in range(3, 12)
    }
    out = g.plan(
        open_orders=[],
        prev_active=prev,
        grid=built,
        mid=63000,
        size_base=1.0,
        seeded=True,
        max_writes=2,
    )
    assert len(out["intents"]) <= 2


def test_stop_boundaries():
    # stop lines: lower=97*0.98=95.06, upper=103*1.02=105.06
    assert r.check_stop(95.0, lower=97, upper=103, stop_buffer=0.02) == "below"
    assert r.check_stop(95.06, lower=97, upper=103, stop_buffer=0.02) is None  # boundary: strict <
    assert r.check_stop(96.5, lower=97, upper=103, stop_buffer=0.02) is None
    assert r.check_stop(105.1, lower=97, upper=103, stop_buffer=0.02) == "above"
    assert r.check_stop(105.06, lower=97, upper=103, stop_buffer=0.02) is None  # boundary: strict >
    assert r.check_stop(105, lower=97, upper=103, stop_buffer=0.02) is None


def test_skip_asymmetric():
    assert r.should_skip(8.0, 7.0) is True
    assert r.should_skip(6.9, 7.0) is False
    assert r.should_skip(-10.0, 7.0) is False  # crash weeks are NOT skipped


if __name__ == "__main__":
    for fn in (
        test_build_grid,
        test_build_absolute_grid,
        test_build_absolute_grid_matches_percent_conversion,
        test_build_absolute_grid_rejects_bad_bounds,
        test_missing_level_indices,
        test_resolve_fill_missing_pending,
        test_resolve_fill_missing_filled,
        test_resolve_fill_missing_lost_without_position,
        test_seed_orders_long_mode,
        test_seed_orders_neutral_mode,
        test_replacement,
        test_plan_seed,
        test_plan_detects_fill_and_places_replacement,
        test_plan_sell_fill_counts_rung,
        test_plan_reseed_uses_anchor_not_mid,
        test_plan_seed_only_when_not_seeded,
        test_plan_cancels_orphan_and_duplicate,
        test_plan_max_writes,
        test_stop_boundaries,
        test_skip_asymmetric,
    ):
        fn()
    print("test_grid OK")
