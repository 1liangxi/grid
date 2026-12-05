"""Classic equal-spacing grid: build / seed / replacement / reconciliation.

Strategy semantics mirror the validated backtest (WEEKEND_GRID_REPORT.md):
- levels: anchor price ± range_pct, `grid_levels` points, quantized to the symbol tick;
- seed: buy limits strictly below anchor (mode="long"), skip band near price;
- replacement: buy fill -> sell at upper neighbour (reduceOnly); sell fill -> buy at lower neighbour;
- reconciliation: compare exchange open orders vs locally tracked orders to infer
  fills, cancel misplaced/duplicate orders, re-seed gaps (classic-grid pattern).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any

from .sodex_client import SIDE_BUY, SIDE_SELL


@dataclass
class BuiltGrid:
    levels: list[float]
    spacing: float
    lower: float
    upper: float
    count: int


class GridQuantizationError(ValueError):
    """Raised when tick quantization collapses a grid below three levels."""


@dataclass
class SeedOrder:
    level_index: int
    price: float
    side: int
    reduce_only: bool


@dataclass
class Intent:
    kind: str  # "place" | "cancel"
    order: dict[str, Any] | None = None
    order_id: str | None = None


def _decimal_price(value: float, name: str) -> Decimal:
    try:
        out = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须是有限数字") from exc
    if not out.is_finite():
        raise ValueError(f"{name} 必须是有限数字")
    return out


def _tick_number(value: Decimal) -> float:
    """Keep legacy integer outputs for integral ticks, floats otherwise."""
    if value == value.to_integral_value():
        return int(value)
    return float(value)


def build_absolute_grid(lower: float, upper: float, grid_levels: int, tick: float = 1.0) -> BuiltGrid:
    """Build a grid from an explicit absolute band (percent mode's building block)."""
    lower_d = _decimal_price(lower, "lower")
    upper_d = _decimal_price(upper, "upper")
    tick_d = _decimal_price(tick, "tick")
    if lower_d >= upper_d:
        raise ValueError("绝对区间下限必须小于上限")
    if grid_levels < 3:
        raise ValueError("grid_levels 必须 >= 3")
    if tick_d <= 0:
        raise ValueError("tick 必须 > 0")
    step = (upper_d - lower_d) / Decimal(grid_levels - 1)
    raw = [lower_d + step * i for i in range(grid_levels)]
    levels = [
        _tick_number(
            (value / tick_d).to_integral_value(rounding=ROUND_HALF_EVEN) * tick_d
        )
        for value in raw
    ]
    levels = sorted(set(levels))
    if len(levels) < 3:
        raise GridQuantizationError("取整后网格层数不足")
    spacing = (levels[-1] - levels[0]) / (len(levels) - 1)
    return BuiltGrid(levels=levels, spacing=spacing, lower=levels[0], upper=levels[-1], count=len(levels))


def build_grid(anchor: float, range_pct: float, grid_levels: int, tick: float = 1.0) -> BuiltGrid:
    """Percent mode: anchor ± range_pct converted to an absolute band."""
    lower_f = anchor * (1 - range_pct)
    upper_f = anchor * (1 + range_pct)
    return build_absolute_grid(lower_f, upper_f, grid_levels, tick)


def build_range_weekly_grid(
    anchor: float, width_pct: float, grid_levels: int, tick: float = 1.0
) -> BuiltGrid:
    """Range-weekly mode: anchor-centred band of total width `width_pct`.

    Matches the backtest grid: levels = linspace(anchor*(1-w/2), anchor*(1+w/2), n).
    """
    w = float(width_pct)
    return build_absolute_grid(anchor * (1 - w / 2), anchor * (1 + w / 2), grid_levels, tick)


def seed_orders(
    grid: BuiltGrid,
    price: float,
    mode: str = "long",
    skip_band: float = 0.25,
) -> list[SeedOrder]:
    """Initial orders: buys strictly below current price (long mode)."""
    band = grid.spacing * skip_band
    out: list[SeedOrder] = []
    for i, lvl in enumerate(grid.levels):
        if abs(lvl - price) < band:
            continue
        if lvl < price and mode in ("long", "neutral"):
            out.append(SeedOrder(level_index=i, price=lvl, side=SIDE_BUY, reduce_only=False))
        elif lvl > price and mode == "neutral":
            out.append(SeedOrder(level_index=i, price=lvl, side=SIDE_SELL, reduce_only=False))
    return out


def missing_level_indices(
    levels: list[float],
    price: float,
    mid: float,
    skip_band: float,
    spacing: float,
) -> list[int]:
    """Absolute-mode 'fill missing' levels: below the band mid yet above price.

    A mid-anchored grid would have buy orders on the lower half of the band.
    Levels in that half that are currently above the market price cannot be
    seeded as resting buys, so they are consolidated into one maker order
    slightly below the market (fill-missing feature).
    """
    band = spacing * skip_band
    return [
        i
        for i, lvl in enumerate(levels)
        if lvl < mid and lvl > price + band
    ]


def resolve_fill_missing(
    fm: dict | None,
    open_orders: list[dict],
    position_qty: float,
) -> tuple[list[dict], dict, dict | None]:
    """Reconcile the consolidated fill-missing order.

    Returns (open_orders_filtered, extra_prev_active, fm_next):
    - order still resting  -> keep it out of the normal reconciliation (no orphan cancel)
    - order gone + position -> treat missing levels as bought (grid will arm sells)
    - order gone + no position -> drop it (was cancelled, not filled)
    """
    if not fm:
        return open_orders, {}, None
    cl = fm["clOrdID"]
    order = next(
        (o for o in open_orders if (o.get("clOrdID") or o.get("orderID")) == cl),
        None,
    )
    if order is not None:
        return [o for o in open_orders if o is not order], {}, fm
    need = len(fm["levels"]) * fm["size"]
    if position_qty >= need * 0.5:
        extra = {
            f"fill-{i}": {
                "level_index": i,
                "side": SIDE_BUY,
                "price": fm["price"],
                "size": fm["size"],
            }
            for i in fm["levels"]
        }
        return open_orders, extra, None
    return open_orders, {}, None


def replacement_for(
    filled_side: int,
    level_index: int,
    grid: BuiltGrid,
    mode: str = "long",
    position_qty: float = 0.0,
) -> SeedOrder | None:
    """Build the adjacent replacement without increasing neutral-mode exposure.

    Directional modes retain their established semantics.  In neutral mode,
    reduce-only follows the *current* signed net position: a SELL only reduces
    a long position and a BUY only reduces a short position.  This prevents a
    neutral replacement from accidentally growing the opposite-side exposure.
    """
    if filled_side == SIDE_BUY:
        j = level_index + 1
        if j >= len(grid.levels):
            return None
        reduce_only = mode == "long" or (mode == "neutral" and position_qty > 1e-9)
        return SeedOrder(
            level_index=j,
            price=grid.levels[j],
            side=SIDE_SELL,
            reduce_only=reduce_only,
        )
    j = level_index - 1
    if j < 0:
        return None
    reduce_only = mode == "short" or (mode == "neutral" and position_qty < -1e-9)
    return SeedOrder(
        level_index=j,
        price=grid.levels[j],
        side=SIDE_BUY,
        reduce_only=reduce_only,
    )


def match_level_index(price: float, grid: BuiltGrid) -> int:
    best, best_dist = -1, float("inf")
    for i, lvl in enumerate(grid.levels):
        d = abs(lvl - price)
        if d < best_dist:
            best, best_dist = i, d
    if best_dist > grid.spacing * 0.4:
        return -1
    return best


def lockdown_filter(
    place_intents: list[Intent],
    open_orders: list[dict[str, Any]],
    next_active: dict[str, dict[str, Any]],
    pos_signed: float,
    lock_levels: int,
    size_base: float,
) -> tuple[list[Intent], list[str], dict, dict, tuple[bool, bool]]:
    """装死模式（one-way lockdown, SODEX 单向下无法多空双开）。

    当净持仓达到 `lock_levels` 层时，冻结"会增加该方向暴露"的挂单：
      - 过滤掉 place 意图里同方向的单（买单 in long-lock / 卖单 in short-lock），
        移入 frozen 等待解除后恢复；
      - 撤掉交易所里已经挂着的同方向单（防止价格继续走时继续加仓），
        并从 next_active 移除（避免下一 tick 被误判为丢单重挂）。
    止盈方向（减少暴露）的单照常保留。

    返回 (kept_place, extra_cancel_ids, frozen, updated_next_active, (long_locked, short_locked))。
    """
    # Every WeekendGridBot placement source (planner, legacy retry queue, and
    # lockdown release) passes this boundary. Keep one intent per side/level so
    # a durable replacement marker and an older retry-queue entry can never
    # generate two exchange writes for the same rung in one tick. Planner
    # intents arrive first and therefore remain authoritative when duplicated.
    unique_place_intents: list[Intent] = []
    seen_place_keys: set[tuple[int, int]] = set()
    for intent in place_intents:
        if intent.kind != "place" or not intent.order:
            unique_place_intents.append(intent)
            continue
        level_index = intent.order.get("level_index")
        side = intent.order.get("side")
        if level_index is None or side is None:
            unique_place_intents.append(intent)
            continue
        key = (int(side), int(level_index))
        if key in seen_place_keys:
            continue
        seen_place_keys.add(key)
        unique_place_intents.append(intent)
    # Keep the caller's list normalized even when inventory is not locked.
    # tick_active() has multiple placement sources and later continues to use
    # this same list object, so dedupe is a boundary invariant, not a lockdown
    # side effect.
    place_intents[:] = unique_place_intents

    # Execution-journal ambiguity is a stronger write lock than inventory
    # lockdown. The planner has already frozen its intents; retain that freeze
    # here as well so LiveEngine cannot resurrect a frozen order afterwards.
    if any(bool(order.get("_ambiguous_pending")) for order in open_orders):
        return [], [], {}, next_active, (True, True)

    lock_qty = lock_levels * size_base
    # 浮点容差：恰好等于阈值时保守视为已锁定
    long_locked = pos_signed >= lock_qty - 1e-9
    short_locked = pos_signed <= -lock_qty + 1e-9
    frozen: dict[tuple[int, int], dict[str, Any]] = {}
    extra_cancels: list[str] = []
    if not (long_locked or short_locked):
        return place_intents, extra_cancels, frozen, next_active, (False, False)

    def locked_side(side: int) -> bool:
        return (side == SIDE_BUY and long_locked) or (side == SIDE_SELL and short_locked)

    kept: list[Intent] = []
    for it in place_intents:
        if it.kind == "place" and it.order:
            side = it.order["side"]
            if locked_side(side):
                # A replacement retry already has its own durable local marker;
                # do not duplicate that state into frozen_orders.
                if it.order.get("_replacement_retry"):
                    continue
                key = f"{side}:{it.order['level_index']}"
                frozen[key] = {
                    "level_index": it.order["level_index"],
                    "side": side,
                    "price": it.order["price"],
                    "size": it.order["size"],
                }
                continue
        kept.append(it)

    for o in open_orders:
        side = o.get("side")
        if side not in (SIDE_BUY, SIDE_SELL) or not locked_side(side):
            continue
        oid = o.get("orderID") or o.get("clOrdID")
        if oid and oid not in extra_cancels:
            extra_cancels.append(oid)

    for key in list(next_active):
        info = next_active[key]
        if info.get("_replacement_pending"):
            continue
        side = info.get("side")
        if side in (SIDE_BUY, SIDE_SELL) and locked_side(side):
            fk = f"{side}:{info.get('level_index')}"
            if fk not in frozen:
                frozen[fk] = {
                    "level_index": info.get("level_index"),
                    "side": side,
                    "price": info.get("price"),
                    "size": info.get("size"),
                }
            del next_active[key]

    return kept, extra_cancels, frozen, next_active, (long_locked, short_locked)


def plan(
    *,
    open_orders: list[dict[str, Any]],
    prev_active: dict[str, dict[str, Any]],
    grid: BuiltGrid,
    mid: float,
    anchor: float | None = None,
    size_base: float,
    mode: str = "long",
    skip_band: float = 0.25,
    seeded: bool,
    max_writes: int = 10,
    max_open_orders: int | None = None,
    traded: set[str] | None = None,
    lost_keys: set[str] | None = None,
    position_qty: float = 0.0,
) -> dict[str, Any]:
    """Reconcile exchange open orders vs tracked orders -> intents.

    open_orders: normalized [{orderID, clOrdID, side, price, size}]
    prev_active: {clOrdID: {level_index, side, price, size}}

    traded: clOrdIDs seen in recent exchange fills. A tracked order that
    disappeared from the book is a FILL only when it appears here (or the key
    is a synthetic "fill-*" level). ``lost_keys`` is reserved for callers that
    have independently proven rejection/cancellation. Otherwise a disappeared
    order remains tracked as unresolved until a later tick supplies terminal
    evidence; this prevents delayed trade history from permanently losing the
    order identity.

    Open orders marked ``_ambiguous_pending`` are durable execution-journal
    placeholders for writes whose acknowledgement is unknown. While any such
    placeholder exists, reconciliation freezes all grid mutations and preserves
    the prior active state. A later confirmed exchange order resolves the
    placeholder without ever issuing a substitute client-order identity.

    ``_replacement_pending`` entries are local retry markers, not exchange
    orders. A confirmed fill creates the marker before its replacement write is
    attempted. The marker survives a definite rejection or write-budget cutoff.
    Once any real tracked identity owns the same side/level, that identity takes
    over the lifecycle even if it filled before the next open-order snapshot.
    This separates "fill confirmed" from "replacement completed" without
    weakening the no-retry rule for ambiguous acknowledgements.

    When two fills in the same tick want the SAME level in opposite
    directions (e.g. a sell at level 2 wants a buy at level 1 while a buy at
    level 0 wants a sell at level 1), the direction is chosen from the price
    vs level position instead of the fill order. SODEX is a one-way account
    (positionSide=BOTH) so there is no independent long/short book: a level
    above the price can only rest a SELL (a BUY there would cross the spread
    and be rejected by the cross-protection), and a level below the price can
    only rest a BUY. Picking that direction keeps the one-order-per-level
    invariant stable without inventing a dual-sided position.
    """
    if any(bool(order.get("_ambiguous_pending")) for order in open_orders):
        return {
            "intents": [],
            "next_active": {str(key): dict(value) for key, value in prev_active.items()},
            "fills": [],
            "completed_rungs": 0,
            "lost": [],
        }

    next_active: dict[str, dict[str, Any]] = {}
    occupied: set[int] = set()
    intents: list[Intent] = []
    orphan_cancels: list[str] = []

    for o in open_orders:
        idx = match_level_index(o["price"], grid) if o.get("price") else -1
        if idx < 0 or idx in occupied:
            oid = o.get("orderID") or o.get("clOrdID")
            if oid:
                orphan_cancels.append(oid)
            continue
        occupied.add(idx)
        key = o.get("clOrdID") or o.get("orderID")
        next_active[str(key)] = {
            "level_index": idx,
            "side": o["side"],
            "price": o["price"],
            "size": o["size"],
        }

    pending_replacements: dict[str, dict[str, Any]] = {}
    for key, prev in prev_active.items():
        if not prev.get("_replacement_pending"):
            continue
        target = int(prev["_target_level_index"])
        matching_replacement = any(
            int(active.get("level_index", -1)) == target
            and active.get("side") == prev.get("side")
            for active in next_active.values()
            if active.get("level_index") is not None
        )
        # A real local identity on the same side/level proves the replacement
        # left the pending-send phase. It may already have filled between two
        # open-order snapshots; terminal handling must now follow that identity
        # (including `traded`) rather than resurrecting the old retry marker.
        matching_sent_identity = any(
            str(other_key) != str(key)
            and not active.get("_replacement_pending")
            and active.get("level_index") is not None
            and int(active["level_index"]) == target
            and active.get("side") == prev.get("side")
            for other_key, active in prev_active.items()
        )
        if matching_replacement or matching_sent_identity:
            continue
        marker = dict(prev)
        next_active[str(key)] = marker
        pending_replacements[str(key)] = marker

    for oid in orphan_cancels:
        if len(intents) >= max_writes:
            break
        intents.append(Intent(kind="cancel", order_id=oid))
    cancels_planned = len(intents)

    fills: list[dict[str, Any]] = []
    lost: list[dict[str, Any]] = []
    for key, prev in prev_active.items():
        if prev.get("_replacement_pending"):
            continue
        if key in next_active:
            continue
        still = any(
            a.get("level_index") == prev["level_index"] and a.get("side") == prev["side"]
            for a in next_active.values()
            if not a.get("_replacement_pending")
        )
        if still:
            continue
        if str(key).startswith("fill-") or (traded is not None and key in traded):
            fills.append(
                {"side": prev["side"], "level_index": prev["level_index"], "price": prev["price"]}
            )
        elif lost_keys and key in lost_keys:
            lost.append(
                {
                    "side": prev["side"],
                    "level_index": prev["level_index"],
                    "price": prev["price"],
                    "size": prev["size"],
                }
            )
        else:
            # No terminal evidence yet. Preserve the exact identity and occupy
            # the level so a delayed fill/cancel snapshot cannot cause a new
            # replacement identity to be manufactured on the next tick.
            #
            # `traded is None` means the trade-history read **failed**, which is
            # not evidence that the order filled. Treating it as a fill is how a
            # failed query manufactured a non-reduce-only replacement order
            # (recheck finding R1); an unknown history lands here, with every other
            # missing identity, and the caller freezes placements on top of it.
            next_active[str(key)] = dict(prev)
            occupied.add(int(prev["level_index"]))

    completed_rungs = 0
    place_slots = (
        max(0, max_open_orders - (len(open_orders) - cancels_planned))
        if max_open_orders is not None
        else float("inf")
    )

    def push_place(
        order: SeedOrder,
        *,
        size: float | None = None,
        replacement_retry: bool = False,
    ) -> bool:
        nonlocal place_slots
        if place_slots <= 0 or len(intents) >= max_writes:
            return False
        payload = {
            "level_index": order.level_index,
            "side": order.side,
            "price": order.price,
            "size": size_base if size is None else size,
            "reduce_only": order.reduce_only,
        }
        if replacement_retry:
            payload["_replacement_retry"] = True
        intents.append(Intent(kind="place", order=payload))
        place_slots -= 1
        return True

    # Retry previously-confirmed fills before creating any new replacement or
    # seed write. The marker remains until a matching real identity takes over.
    for key in sorted(pending_replacements):
        marker = pending_replacements[key]
        target = int(marker["_target_level_index"])
        if target in occupied:
            continue
        retry = SeedOrder(
            level_index=target,
            price=float(marker["price"]),
            side=int(marker["side"]),
            reduce_only=bool(marker.get("reduce_only", False)),
        )
        push_place(
            retry,
            size=float(marker.get("size") or size_base),
            replacement_retry=True,
        )
        # Reserve the level for this planner pass even if the write budget is
        # exhausted; an initial seed must not replace a pending exit/re-entry.
        occupied.add(target)

    # 每层补单候选：同层同向只留一个；同层双向冲突按"价格相对层价"决定
    # （层价>现价 → 卖单等上涨；层价<现价 → 买单等回落），即穿越保护的非穿越方向，
    # 避免成交顺序决定方向，也符合单向账户（SODEX BOTH）无法多空双开的约束
    repl_cand: dict[int, SeedOrder] = {}
    for f in fills:
        repl = replacement_for(
    f["side"],
    f["level_index"],
    grid,
    mode,
    position_qty=position_qty,
)
        if not repl:
            continue
        if f["side"] == SIDE_SELL:
            completed_rungs += 1  # 卖出才代表完成一次往返
        cur = repl_cand.get(repl.level_index)
        if cur is None:
            repl_cand[repl.level_index] = repl
        elif cur.side != repl.side:
            if repl.price > mid and repl.side == SIDE_SELL:
                repl_cand[repl.level_index] = repl
            elif repl.price < mid and repl.side == SIDE_BUY:
                repl_cand[repl.level_index] = repl

    for level_index in sorted(repl_cand):
        repl = repl_cand[level_index]
        if repl.level_index in occupied:
            continue
        marker_key = f"replace-pending:{repl.side}:{repl.level_index}"
        next_active[marker_key] = {
            "_replacement_pending": True,
            "_target_level_index": repl.level_index,
            # Keep the synthetic marker out of Engine occupied-level accounting;
            # only the actual write identity should count as an issued level.
            "level_index": None,
            "side": repl.side,
            "price": repl.price,
            "size": size_base,
            "reduce_only": repl.reduce_only,
        }
        push_place(repl, replacement_retry=True)
        occupied.add(repl.level_index)

    # LiveEngine historically marked seeded=True after its first bounded
    # max_writes pass. Recover that partial initial seed only when there is a
    # visible exchange book but no prior active identity to indicate normal
    # running state. This finishes the remaining initial levels without
    # reintroducing the dangerous "reseed around current price" runtime path.
    recover_partial_seed = bool(seeded and not prev_active and open_orders and not fills and not lost)
    if not seeded or recover_partial_seed:
        # 只在首次部署时铺单。运行中绝不按当前价补单：
        # 否则会在锚点上方加买单（追价），或在买单成交后重复挂同一层（破坏"每层一单"）。
        seed_price = anchor if anchor is not None else mid
        for s in seed_orders(grid, seed_price, mode, skip_band):
            if s.level_index in occupied:
                continue
            if not push_place(s):
                break
            occupied.add(s.level_index)

    return {
        "intents": intents,
        "next_active": next_active,
        "fills": fills,
        "completed_rungs": completed_rungs,
        "lost": lost,
    }
