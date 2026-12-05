"""Retry-queue and margin-guard helpers for the live bot."""

from __future__ import annotations

import sys
import os
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from weekend_grid_bot import grid as g  # noqa: E402
from weekend_grid_bot.bot import WeekendGridBot, acquire_lock  # noqa: E402
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL  # noqa: E402


def make_bot(**cfg_overrides) -> WeekendGridBot:
    base = {
        "grid_notional": 300.0,
        "leverage": 3,
        "grid_levels": 20,
        "margin_reserve_levels": 2,
        "retry_gap_ms": 60_000,
    }
    base.update(cfg_overrides)
    cfg = SimpleNamespace(**base)
    bot = WeekendGridBot.__new__(WeekendGridBot)
    bot.cfg = cfg
    return bot


def test_live_pid_lock_does_not_expire_by_age():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        lock = data_dir / "bot.pid"
        lock.write_text(str(os.getpid()), encoding="utf-8")
        old = time.time() - 3 * 3600
        os.utime(lock, (old, old))
        try:
            acquire_lock(data_dir)
        except SystemExit:
            pass
        else:
            raise AssertionError("a live PID must keep the lock regardless of file age")


def test_upsert_retry_new_and_increment():
    bot = make_bot()
    queue: list[dict] = []
    order = {"level_index": 5, "side": SIDE_BUY, "price": 62000, "size": 0.00024, "reduce_only": False}
    bot._upsert_retry(queue, order)
    assert len(queue) == 1
    assert queue[0]["attempts"] == 0
    assert queue[0]["last_attempt_ms"] == 0
    bot._upsert_retry(queue, order, attempts=1)
    assert queue[0]["attempts"] == 1
    assert queue[0]["last_attempt_ms"] > 0
    bot._upsert_retry(queue, order, attempts=1)
    assert queue[0]["attempts"] == 2


def test_drop_retry_removes_level():
    bot = make_bot()
    queue = [
        {"level_index": 5, "side": SIDE_BUY, "price": 62000, "size": 0.00024, "attempts": 1, "last_attempt_ms": 0},
        {"level_index": 7, "side": SIDE_SELL, "price": 63000, "size": 0.00024, "attempts": 0, "last_attempt_ms": 0},
    ]
    bot._drop_retry(queue, 5, SIDE_BUY)
    assert len(queue) == 1
    assert queue[0]["level_index"] == 7


def test_pending_retry_intents_gap():
    bot = make_bot()
    now = 1_000_000
    queue = [
        # 从未尝试过 -> 立即可重试
        {"level_index": 5, "side": SIDE_BUY, "price": 62000, "size": 0.00024, "last_attempt_ms": 0},
        # 刚失败过 -> 需等 retry_gap
        {"level_index": 7, "side": SIDE_SELL, "price": 63000, "size": 0.00024, "last_attempt_ms": now - 10_000},
        # 已过间隔 -> 可重试
        {"level_index": 9, "side": SIDE_BUY, "price": 62200, "size": 0.00024, "last_attempt_ms": now - 120_000},
    ]
    intents = bot._pending_retry_intents(queue, now, 10)
    prices = [i.order["price"] for i in intents]
    assert 62000 in prices
    assert 63000 not in prices
    assert 62200 in prices


def test_pending_retry_intents_max_writes():
    bot = make_bot()
    queue = [
        {"level_index": i, "side": SIDE_BUY, "price": 62000 + i, "size": 0.00024, "last_attempt_ms": 0}
        for i in range(5)
    ]
    assert len(bot._pending_retry_intents(queue, 1_000_000, 3)) == 3


def test_batch_margin_excludes_reduce_only():
    bot = make_bot()
    place = g.Intent(kind="place", order={"price": 63000, "size": 0.00024, "reduce_only": False})
    reduce = g.Intent(kind="place", order={"price": 63000, "size": 0.00024, "reduce_only": True})
    cancel = g.Intent(kind="cancel", order_id="x")
    assert abs(bot._batch_margin([place, reduce, cancel]) - 63000 * 0.00024 / 3) < 1e-6


def test_margin_reserve():
    assert abs(make_bot()._margin_reserve() - 2 * (300 / 3 / 20)) < 1e-9
    assert abs(make_bot(margin_reserve_levels=0)._margin_reserve()) < 1e-9


def test_required_margin_neutral_estimates_half_slots():
    bot = make_bot(grid_levels=20, grid_side="neutral", min_margin_factor=1.0)
    req = bot.required_margin()
    assert req["levels"] == 20
    assert abs(req["per_level"] - 300 / 3 / 20) < 1e-9
    assert req["slots"] == 30  # 20 层挂单 + 最多 10 层持仓
    assert abs(req["total"] - 30 * 5.0) < 1e-6


def test_required_margin_long_uses_full_slots():
    bot = make_bot(grid_levels=20, grid_side="long", min_margin_factor=1.0)
    req = bot.required_margin()
    assert req["slots"] == 20


def test_required_margin_neutral_uses_real_level_split():
    bot = make_bot(grid_levels=20, grid_side="neutral", min_margin_factor=1.0)
    levels = list(range(62000, 63571, 83))
    req = bot.required_margin(levels, anchor=62702)
    above = sum(1 for l in levels if l > 62702)
    below = sum(1 for l in levels if l < 62702)
    assert req["slots"] == len(levels) + max(above, below)


def test_max_affordable_notional():
    bot = make_bot(grid_levels=20, grid_side="neutral", min_margin_factor=1.0)
    # 每层 5U，30 槽 -> 150U 全网格；余额 132.65 -> 名义 <= 132.65*3/(30/20)=265.3 -> 260
    assert bot.max_affordable_notional(132.65) == 260.0
    bot2 = make_bot(grid_levels=20, grid_side="long", min_margin_factor=1.0)
    # long 模式全网格只需 notional/lev，100U 余额 @3x -> 可配 300 名义
    assert bot2.max_affordable_notional(100) == 300.0


def test_split_crossed():
    buy = g.Intent(kind="place", order={"side": SIDE_BUY, "price": 64000, "size": 0.001})
    buy_ok = g.Intent(kind="place", order={"side": SIDE_BUY, "price": 63800, "size": 0.001})
    sell = g.Intent(kind="place", order={"side": SIDE_SELL, "price": 63900, "size": 0.001})
    sell_ok = g.Intent(kind="place", order={"side": SIDE_SELL, "price": 64100, "size": 0.001})
    cancel = g.Intent(kind="cancel", order_id="x")
    kept, crossed = WeekendGridBot._split_crossed([buy, buy_ok, sell, sell_ok, cancel], bid=63950, ask=63980)
    assert buy in crossed   # 买单 64000 >= ask 63980 -> 穿越
    assert sell in crossed  # 卖单 63900 <= bid 63950 -> 穿越
    assert buy_ok in kept
    assert sell_ok in kept
    assert cancel in kept


def test_classify_suspects_fill_via_position():
    bot = make_bot()
    prev = {"b1": {"level_index": 5, "side": SIDE_BUY, "price": 63800, "size": 0.001}}
    suspect = {}
    # 第一 tick：新消失 -> 挂起
    fills, lost = bot._classify_suspects(prev, ["b1"], set(), suspect, pos_qty=0.0)
    assert fills == set() and lost == set()
    assert "b1" in suspect
    # 第二 tick：仓位 +0.001（买入成交效果）-> 确认成交
    fills, lost = bot._classify_suspects(prev, ["b1"], set(), suspect, pos_qty=0.001)
    assert fills == {"b1"} and lost == set()
    assert "b1" not in suspect


def test_classify_suspects_lost_after_ticks():
    bot = make_bot(lost_confirm_ticks=3)
    prev = {"s1": {"level_index": 5, "side": SIDE_SELL, "price": 63900, "size": 0.001}}
    suspect = {}
    fills, lost = bot._classify_suspects(prev, ["s1"], set(), suspect, pos_qty=0.0)
    assert lost == set()
    fills, lost = bot._classify_suspects(prev, ["s1"], set(), suspect, pos_qty=0.0)
    assert lost == set()
    fills, lost = bot._classify_suspects(prev, ["s1"], set(), suspect, pos_qty=0.0)
    assert lost == {"s1"}
    assert "s1" not in suspect


def test_classify_suspects_confirmed_by_trades():
    bot = make_bot()
    prev = {"b1": {"level_index": 5, "side": SIDE_BUY, "price": 63800, "size": 0.001}}
    suspect = {}
    fills, lost = bot._classify_suspects(prev, ["b1"], {"b1"}, suspect, pos_qty=0.0)
    assert fills == set() and lost == set()
    assert "b1" not in suspect  # 成交明细可见 -> 直接按成交处理，不再挂起

def test_build_built_grid_uses_exchange_tick_size():
    bot = make_bot(grid_mode="absolute", grid_lower=100.10, grid_upper=101.10, grid_levels=6)
    bot.tick_size = 0.25
    bot.state = {"lower": 100.10, "upper": 101.10, "anchor_mid": 100.60}
    built = bot._build_built_grid()
    assert built.levels
    assert all(abs((price / 0.25) - round(price / 0.25)) < 1e-9 for price in built.levels)


def test_build_built_grid_defaults_to_legacy_one_dollar_tick_for_old_fixtures():
    bot = make_bot(grid_mode="absolute", grid_lower=100.10, grid_upper=105.10, grid_levels=6)
    bot.state = {"lower": 100.10, "upper": 105.10, "anchor_mid": 102.60}
    built = bot._build_built_grid()
    assert all(float(price).is_integer() for price in built.levels)
