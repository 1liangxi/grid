"""Grid engine variants inspired by popular GitHub grid bots.

Baseline engine: weekend_grid_bot/scripts/backtest_grid.run_neutral_live
(one-way neutral grid, SODEX-compatible). This module adds three variants:

  1. per-level risk (Hummingbot Triple Barrier):
       each grid level has its own stop loss (+ optional time limit), the
       whole-grid stop is replaced by per-level exits; levels re-arm.
  2. activation bounds (Hummingbot activation_bounds):
       new entries only fill when the market is within `act_pct` of the
       level; take-profit closes are always active. Keeps capital near price.
  3. lockdown (AS-Grid):
       when one-direction inventory exceeds `lock_levels`, freeze NEW entries
       in that direction; take-profit closes (and the opposite direction)
       continue. No forced whole-grid liquidation.

All engines consume per-week numpy arrays for speed:
    wk = dict(o=..., h=..., l=..., c=..., ts_ms=..., start_price=...)
"""

from __future__ import annotations

import numpy as np


def to_arrays(session_df, start_price: float | None = None) -> dict:
    o = session_df["open"].to_numpy(dtype=float)
    h = session_df["high"].to_numpy(dtype=float)
    l = session_df["low"].to_numpy(dtype=float)
    c = session_df["close"].to_numpy(dtype=float)
    ts = session_df["ts_utc"].astype("int64").to_numpy() // 10**6
    return {
        "o": o,
        "h": h,
        "l": l,
        "c": c,
        "ts_ms": ts,
        "start_price": float(start_price if start_price is not None else o[0]),
    }


def _levels(start_price, n_levels, range_pct, levels, skip_band):
    if levels is not None:
        lv = np.asarray(levels, dtype=float)
        lower, upper = float(lv[0]), float(lv[-1])
    else:
        lower = start_price * (1 - range_pct)
        upper = start_price * (1 + range_pct)
        lv = np.linspace(lower, upper, n_levels)
    spacing = float(lv[1] - lv[0]) if len(lv) > 1 else 0.0
    band = spacing * skip_band
    return lv, lower, upper, band


def _wrap_result(res: dict, n_buys, n_sells, round_trips, fees, funding_total,
                 stopped) -> dict:
    res.update(
        {
            "n_buys": n_buys,
            "n_sells": n_sells,
            "round_trips": round_trips,
            "fees": fees,
            "funding_total": funding_total,
            "stopped": stopped,
        }
    )
    return res


def run_neutral_baseline_arr(
    wk,
    capital,
    n_levels,
    range_pct,
    maker_fee,
    taker_fee,
    hourly_funding=0.0,
    stop_buffer=0.0,
    skip_band=0.25,
    levels=None,
    funding_mode="both_pay",
) -> dict:
    """Array port of backtest_grid.run_neutral_live (used as the reference)."""
    o, h, l, c, ts = wk["o"], wk["h"], wk["l"], wk["c"], wk["ts_ms"]
    start_price = wk["start_price"]
    lv, lower, upper, band = _levels(start_price, n_levels, range_pct, levels, skip_band)
    q = capital / n_levels / start_price

    buy_levels = {i for i, x in enumerate(lv) if x < start_price - band}
    sell_levels = {i for i, x in enumerate(lv) if x > start_price + band}
    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    cash = capital
    inventory = 0.0
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    n_buys = 0
    n_sells = 0
    round_trips = 0
    stopped = False
    equity = []
    inv_sum = 0.0
    inv_n = 0
    max_inv = 0.0
    max_short = 0.0
    prev = start_price
    last_funding_hour = None

    for t in range(len(c)):
        lo, hi, close = l[t], h[t], c[t]
        # down leg
        for i in range(n_levels):
            if not (lo <= lv[i] < prev):
                continue
            if i + 1 < n_levels and short_qty[i + 1] > 0:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash -= amt + fee
                fees += fee
                realized += short_proceeds[i + 1] - amt - fee
                short_qty[i + 1] = 0.0
                short_proceeds[i + 1] = 0.0
                inventory += q
                round_trips += 1
                n_buys += 1
                continue
            if long_qty[i] == 0 and i in buy_levels:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash -= amt + fee
                fees += fee
                long_qty[i] = q
                long_cost[i] = amt
                inventory += q
                n_buys += 1
        # up leg
        for i in range(1, n_levels):
            if not (lo < lv[i] <= hi):
                continue
            if long_qty[i - 1] > 0:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash += amt - fee
                fees += fee
                realized += (amt - fee) - long_cost[i - 1]
                long_qty[i - 1] = 0.0
                long_cost[i - 1] = 0.0
                inventory -= q
                round_trips += 1
                n_sells += 1
                continue
            if short_qty[i] == 0 and i in sell_levels:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash += amt - fee
                fees += fee
                short_qty[i] = q
                short_proceeds[i] = amt - fee
                inventory -= q
                n_sells += 1

        prev = close
        equity.append(cash + inventory * close)
        max_inv = max(max_inv, abs(inventory) * close)
        max_short = max(max_short, -min(inventory, 0.0) * close)
        inv_sum += abs(inventory) * close
        inv_n += 1

        ts_now = ts[t]
        if hourly_funding and ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            if funding_mode == "signed":
                pay = inventory * close * hourly_funding
            elif funding_mode == "short_pays":
                pay = -inventory * close * hourly_funding
            else:
                pay = abs(inventory) * close * hourly_funding
            cash -= pay
            funding_total += pay

        if stop_buffer and (
            close < lower * (1 - stop_buffer) or close > upper * (1 + stop_buffer)
        ):
            if inventory > 0:
                amt = close * inventory
                fee = amt * taker_fee
                realized += (amt - fee) - long_cost.sum()
                fees += fee
                cash += amt - fee
            elif inventory < 0:
                amt = abs(inventory) * close
                fee = amt * taker_fee
                realized += short_proceeds.sum() - amt - fee
                fees += fee
                cash -= amt + fee
            long_qty[:] = 0.0
            long_cost[:] = 0.0
            short_qty[:] = 0.0
            short_proceeds[:] = 0.0
            inventory = 0.0
            stopped = True
            break

    end_price = float(c[-1])
    if inventory > 0:
        amt = end_price * inventory
        fee = amt * taker_fee
        realized += (amt - fee) - long_cost.sum()
        fees += fee
        cash += amt - fee
    elif inventory < 0:
        amt = abs(inventory) * end_price
        fee = amt * taker_fee
        realized += short_proceeds.sum() - amt - fee
        fees += fee
        cash -= amt + fee

    net_pnl = cash - capital
    equity = np.array(equity)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak)) if len(equity) else 0.0
    return _wrap_result(
        {
            "start_price": float(o[0]),
            "end_price": end_price,
            "session_move_pct": float((h.max() - l.min()) / o[0] * 100),
            "buy_hold_pnl_pct": float((end_price / o[0] - 1) * 100),
            "net_pnl": net_pnl,
            "net_pnl_pct": net_pnl / capital * 100,
            "max_dd_pct": max_dd * 100,
            "max_inv_notional": max_inv,
            "max_short_notional": max_short,
            "avg_inv_notional": (inv_sum / inv_n) if inv_n else 0.0,
        },
        n_buys, n_sells, round_trips, fees, funding_total, stopped,
    )


def run_neutral_per_level_risk(
    wk,
    capital,
    n_levels,
    range_pct,
    maker_fee,
    taker_fee,
    hourly_funding=0.0,
    stop_buffer=0.0,
    skip_band=0.25,
    levels=None,
    funding_mode="both_pay",
    level_stop_pct=0.005,
    max_hold_hours=None,
    rearm=True,
    disaster_buffer=0.0,
) -> dict:
    """Per-level Triple-Barrier grid: TP = next level, SL = entry +/- stop,
    time = max_hold_hours (optional). Levels re-arm after a stop-out.
    `disaster_buffer` optionally keeps a whole-grid kill switch."""
    o, h, l, c, ts = wk["o"], wk["h"], wk["l"], wk["c"], wk["ts_ms"]
    start_price = wk["start_price"]
    lv, lower, upper, band = _levels(start_price, n_levels, range_pct, levels, skip_band)
    q = capital / n_levels / start_price
    buy_levels = {i for i, x in enumerate(lv) if x < start_price - band}
    sell_levels = {i for i, x in enumerate(lv) if x > start_price + band}

    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    long_entry = np.zeros(n_levels)
    long_open_ts = np.zeros(n_levels, dtype=np.int64)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    short_entry = np.zeros(n_levels)
    short_open_ts = np.zeros(n_levels, dtype=np.int64)
    retired = np.zeros(n_levels, dtype=bool)

    cash = capital
    inventory = 0.0
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    n_buys = 0
    n_sells = 0
    round_trips = 0
    stopped = False
    time_exits = 0
    equity = []
    inv_sum = 0.0
    inv_n = 0
    max_inv = 0.0
    max_short = 0.0
    prev = start_price
    last_funding_hour = None
    hold_ms = max_hold_hours * 3_600_000 if max_hold_hours else None

    def close_long(i, price, taker=False):
        nonlocal cash, inventory, fees, realized, n_sells, round_trips
        amt = price * long_qty[i]
        fee = amt * (taker_fee if taker else maker_fee)
        cash += amt - fee
        fees += fee
        realized += (amt - fee) - long_cost[i]
        long_qty[i] = 0.0
        long_cost[i] = 0.0
        long_entry[i] = 0.0
        long_open_ts[i] = 0
        inventory -= q
        n_sells += 1
        round_trips += 1

    def close_short(i, price, taker=False):
        nonlocal cash, inventory, fees, realized, n_buys, round_trips
        amt = price * short_qty[i]
        fee = amt * (taker_fee if taker else maker_fee)
        cash -= amt + fee
        fees += fee
        realized += short_proceeds[i] - amt - fee
        short_qty[i] = 0.0
        short_proceeds[i] = 0.0
        short_entry[i] = 0.0
        short_open_ts[i] = 0
        inventory += q
        n_buys += 1
        round_trips += 1

    def open_long(i, price):
        nonlocal cash, inventory, fees, n_buys
        amt = price * q
        fee = amt * maker_fee
        cash -= amt + fee
        fees += fee
        long_qty[i] = q
        long_cost[i] = amt
        long_entry[i] = price
        long_open_ts[i] = ts[t]
        inventory += q
        n_buys += 1

    def open_short(i, price):
        nonlocal cash, inventory, fees, n_sells
        amt = price * q
        fee = amt * maker_fee
        cash += amt - fee
        fees += fee
        short_qty[i] = q
        short_proceeds[i] = amt - fee
        short_entry[i] = price
        short_open_ts[i] = ts[t]
        inventory -= q
        n_sells += 1

    for t in range(len(c)):
        lo, hi, close = l[t], h[t], c[t]
        stopped_now: set[int] = set()

        # 1) per-level stops first (adverse move)
        if level_stop_pct:
            for i in range(n_levels):
                if long_qty[i] > 0 and lo <= long_entry[i] * (1 - level_stop_pct):
                    close_long(i, long_entry[i] * (1 - level_stop_pct), taker=True)
                    stopped_now.add(i)
                    if not rearm:
                        retired[i] = True
                if short_qty[i] > 0 and hi >= short_entry[i] * (1 + level_stop_pct):
                    close_short(i, short_entry[i] * (1 + level_stop_pct), taker=True)
                    stopped_now.add(i)
                    if not rearm:
                        retired[i] = True

        # 2) grid take-profit / new entries
        for i in range(n_levels):
            if not (lo <= lv[i] < prev):
                continue
            if i + 1 < n_levels and short_qty[i + 1] > 0:
                close_short(i + 1, lv[i])
                continue
            if (
                long_qty[i] == 0
                and i in buy_levels
                and i not in stopped_now
                and not retired[i]
            ):
                open_long(i, lv[i])
        for i in range(1, n_levels):
            if not (lo < lv[i] <= hi):
                continue
            if long_qty[i - 1] > 0:
                close_long(i - 1, lv[i])
                continue
            if (
                short_qty[i] == 0
                and i in sell_levels
                and i not in stopped_now
                and not retired[i]
            ):
                open_short(i, lv[i])

        # 3) time limit
        if hold_ms:
            now = ts[t]
            for i in range(n_levels):
                if long_qty[i] > 0 and now - long_open_ts[i] >= hold_ms:
                    close_long(i, close, taker=True)
                    time_exits += 1
                if short_qty[i] > 0 and now - short_open_ts[i] >= hold_ms:
                    close_short(i, close, taker=True)
                    time_exits += 1

        prev = close
        equity.append(cash + inventory * close)
        max_inv = max(max_inv, abs(inventory) * close)
        max_short = max(max_short, -min(inventory, 0.0) * close)
        inv_sum += abs(inventory) * close
        inv_n += 1

        ts_now = ts[t]
        if hourly_funding and ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            if funding_mode == "signed":
                pay = inventory * close * hourly_funding
            elif funding_mode == "short_pays":
                pay = -inventory * close * hourly_funding
            else:
                pay = abs(inventory) * close * hourly_funding
            cash -= pay
            funding_total += pay

        if disaster_buffer and (
            close < lower * (1 - disaster_buffer) or close > upper * (1 + disaster_buffer)
        ):
            if inventory > 0:
                amt = close * inventory
                fee = amt * taker_fee
                realized += (amt - fee) - long_cost.sum()
                fees += fee
                cash += amt - fee
            elif inventory < 0:
                amt = abs(inventory) * close
                fee = amt * taker_fee
                realized += short_proceeds.sum() - amt - fee
                fees += fee
                cash -= amt + fee
            long_qty[:] = 0.0
            long_cost[:] = 0.0
            long_entry[:] = 0.0
            long_open_ts[:] = 0
            short_qty[:] = 0.0
            short_proceeds[:] = 0.0
            short_entry[:] = 0.0
            short_open_ts[:] = 0
            inventory = 0.0
            stopped = True
            break

    end_price = float(c[-1])
    if inventory > 0:
        amt = end_price * inventory
        fee = amt * taker_fee
        realized += (amt - fee) - long_cost.sum()
        fees += fee
        cash += amt - fee
    elif inventory < 0:
        amt = abs(inventory) * end_price
        fee = amt * taker_fee
        realized += short_proceeds.sum() - amt - fee
        fees += fee
        cash -= amt + fee

    net_pnl = cash - capital
    equity = np.array(equity)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak)) if len(equity) else 0.0
    return _wrap_result(
        {
            "start_price": float(o[0]),
            "end_price": end_price,
            "session_move_pct": float((h.max() - l.min()) / o[0] * 100),
            "buy_hold_pnl_pct": float((end_price / o[0] - 1) * 100),
            "net_pnl": net_pnl,
            "net_pnl_pct": net_pnl / capital * 100,
            "max_dd_pct": max_dd * 100,
            "max_inv_notional": max_inv,
            "max_short_notional": max_short,
            "avg_inv_notional": (inv_sum / inv_n) if inv_n else 0.0,
            "time_exits": time_exits,
        },
        n_buys, n_sells, round_trips, fees, funding_total, stopped,
    )


def run_neutral_activation(
    wk,
    capital,
    n_levels,
    range_pct,
    maker_fee,
    taker_fee,
    hourly_funding=0.0,
    stop_buffer=0.0,
    skip_band=0.25,
    levels=None,
    funding_mode="both_pay",
    act_pct=0.005,
) -> dict:
    """Activation bounds: new entries fill only if the market is within
    `act_pct` of the level when the order would have been resting. TP closes
    always active."""
    o, h, l, c, ts = wk["o"], wk["h"], wk["l"], wk["c"], wk["ts_ms"]
    start_price = wk["start_price"]
    lv, lower, upper, band = _levels(start_price, n_levels, range_pct, levels, skip_band)
    q = capital / n_levels / start_price
    buy_levels = {i for i, x in enumerate(lv) if x < start_price - band}
    sell_levels = {i for i, x in enumerate(lv) if x > start_price + band}

    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    cash = capital
    inventory = 0.0
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    n_buys = 0
    n_sells = 0
    round_trips = 0
    stopped = False
    equity = []
    inv_sum = 0.0
    inv_n = 0
    max_inv = 0.0
    max_short = 0.0
    prev = start_price
    last_funding_hour = None

    for t in range(len(c)):
        lo, hi, close = l[t], h[t], c[t]
        for i in range(n_levels):
            if not (lo <= lv[i] < prev):
                continue
            if i + 1 < n_levels and short_qty[i + 1] > 0:
                # TP close of a short: always active
                amt = lv[i] * q
                fee = amt * maker_fee
                cash -= amt + fee
                fees += fee
                realized += short_proceeds[i + 1] - amt - fee
                short_qty[i + 1] = 0.0
                short_proceeds[i + 1] = 0.0
                inventory += q
                round_trips += 1
                n_buys += 1
                continue
            # new long entry: order only resting when price within act window
            if (
                long_qty[i] == 0
                and i in buy_levels
                and prev <= lv[i] * (1 + act_pct)
            ):
                amt = lv[i] * q
                fee = amt * maker_fee
                cash -= amt + fee
                fees += fee
                long_qty[i] = q
                long_cost[i] = amt
                inventory += q
                n_buys += 1
        for i in range(1, n_levels):
            if not (lo < lv[i] <= hi):
                continue
            if long_qty[i - 1] > 0:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash += amt - fee
                fees += fee
                realized += (amt - fee) - long_cost[i - 1]
                long_qty[i - 1] = 0.0
                long_cost[i - 1] = 0.0
                inventory -= q
                round_trips += 1
                n_sells += 1
                continue
            if (
                short_qty[i] == 0
                and i in sell_levels
                and prev >= lv[i] * (1 - act_pct)
            ):
                amt = lv[i] * q
                fee = amt * maker_fee
                cash += amt - fee
                fees += fee
                short_qty[i] = q
                short_proceeds[i] = amt - fee
                inventory -= q
                n_sells += 1

        prev = close
        equity.append(cash + inventory * close)
        max_inv = max(max_inv, abs(inventory) * close)
        max_short = max(max_short, -min(inventory, 0.0) * close)
        inv_sum += abs(inventory) * close
        inv_n += 1

        ts_now = ts[t]
        if hourly_funding and ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            if funding_mode == "signed":
                pay = inventory * close * hourly_funding
            elif funding_mode == "short_pays":
                pay = -inventory * close * hourly_funding
            else:
                pay = abs(inventory) * close * hourly_funding
            cash -= pay
            funding_total += pay

        if stop_buffer and (
            close < lower * (1 - stop_buffer) or close > upper * (1 + stop_buffer)
        ):
            if inventory > 0:
                amt = close * inventory
                fee = amt * taker_fee
                realized += (amt - fee) - long_cost.sum()
                fees += fee
                cash += amt - fee
            elif inventory < 0:
                amt = abs(inventory) * close
                fee = amt * taker_fee
                realized += short_proceeds.sum() - amt - fee
                fees += fee
                cash -= amt + fee
            long_qty[:] = 0.0
            long_cost[:] = 0.0
            short_qty[:] = 0.0
            short_proceeds[:] = 0.0
            inventory = 0.0
            stopped = True
            break

    end_price = float(c[-1])
    if inventory > 0:
        amt = end_price * inventory
        fee = amt * taker_fee
        realized += (amt - fee) - long_cost.sum()
        fees += fee
        cash += amt - fee
    elif inventory < 0:
        amt = abs(inventory) * end_price
        fee = amt * taker_fee
        realized += short_proceeds.sum() - amt - fee
        fees += fee
        cash -= amt + fee

    net_pnl = cash - capital
    equity = np.array(equity)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak)) if len(equity) else 0.0
    return _wrap_result(
        {
            "start_price": float(o[0]),
            "end_price": end_price,
            "session_move_pct": float((h.max() - l.min()) / o[0] * 100),
            "buy_hold_pnl_pct": float((end_price / o[0] - 1) * 100),
            "net_pnl": net_pnl,
            "net_pnl_pct": net_pnl / capital * 100,
            "max_dd_pct": max_dd * 100,
            "max_inv_notional": max_inv,
            "max_short_notional": max_short,
            "avg_inv_notional": (inv_sum / inv_n) if inv_n else 0.0,
        },
        n_buys, n_sells, round_trips, fees, funding_total, stopped,
    )


def run_neutral_lockdown(
    wk,
    capital,
    n_levels,
    range_pct,
    maker_fee,
    taker_fee,
    hourly_funding=0.0,
    stop_buffer=0.0,
    skip_band=0.25,
    levels=None,
    funding_mode="both_pay",
    lock_levels=6,
    disaster_buffer=0.0,
    expansion_buffer=0.0,
) -> dict:
    """AS-Grid lockdown: freeze new entries on a side once its inventory
    exceeds `lock_levels`; TP closes and the opposite side keep trading.
    Optional whole-grid disaster stop."""
    o, h, l, c, ts = wk["o"], wk["h"], wk["l"], wk["c"], wk["ts_ms"]
    start_price = wk["start_price"]
    lv, lower, upper, band = _levels(start_price, n_levels, range_pct, levels, skip_band)
    q = capital / n_levels / start_price
    buy_levels = {i for i, x in enumerate(lv) if x < start_price - band}
    sell_levels = {i for i, x in enumerate(lv) if x > start_price + band}

    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    cash = capital
    inventory = 0.0
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    n_buys = 0
    n_sells = 0
    round_trips = 0
    stopped = False
    equity = []
    inv_sum = 0.0
    inv_n = 0
    max_inv = 0.0
    max_short = 0.0
    prev = start_price
    last_funding_hour = None
    lock_q = lock_levels * q

    for t in range(len(c)):
        lo, hi, close = l[t], h[t], c[t]
        long_locked = inventory >= lock_q
        short_locked = inventory <= -lock_q

        for i in range(n_levels):
            if not (lo <= lv[i] < prev):
                continue
            if i + 1 < n_levels and short_qty[i + 1] > 0:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash -= amt + fee
                fees += fee
                realized += short_proceeds[i + 1] - amt - fee
                short_qty[i + 1] = 0.0
                short_proceeds[i + 1] = 0.0
                inventory += q
                round_trips += 1
                n_buys += 1
                continue
            if long_qty[i] == 0 and i in buy_levels and not long_locked:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash -= amt + fee
                fees += fee
                long_qty[i] = q
                long_cost[i] = amt
                inventory += q
                n_buys += 1
        for i in range(1, n_levels):
            if not (lo < lv[i] <= hi):
                continue
            if long_qty[i - 1] > 0:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash += amt - fee
                fees += fee
                realized += (amt - fee) - long_cost[i - 1]
                long_qty[i - 1] = 0.0
                long_cost[i - 1] = 0.0
                inventory -= q
                round_trips += 1
                n_sells += 1
                continue
            if short_qty[i] == 0 and i in sell_levels and not short_locked:
                amt = lv[i] * q
                fee = amt * maker_fee
                cash += amt - fee
                fees += fee
                short_qty[i] = q
                short_proceeds[i] = amt - fee
                inventory -= q
                n_sells += 1

        prev = close
        equity.append(cash + inventory * close)
        max_inv = max(max_inv, abs(inventory) * close)
        max_short = max(max_short, -min(inventory, 0.0) * close)
        inv_sum += abs(inventory) * close
        inv_n += 1

        ts_now = ts[t]
        if hourly_funding and ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            if funding_mode == "signed":
                pay = inventory * close * hourly_funding
            elif funding_mode == "short_pays":
                pay = -inventory * close * hourly_funding
            else:
                pay = abs(inventory) * close * hourly_funding
            cash -= pay
            funding_total += pay

        exp_hit = bool(expansion_buffer) and (
            close < start_price * (1 - expansion_buffer)
            or close > start_price * (1 + expansion_buffer)
        )
        if disaster_buffer and (
            exp_hit
            or close < lower * (1 - disaster_buffer)
            or close > upper * (1 + disaster_buffer)
        ):
            if inventory > 0:
                amt = close * inventory
                fee = amt * taker_fee
                realized += (amt - fee) - long_cost.sum()
                fees += fee
                cash += amt - fee
            elif inventory < 0:
                amt = abs(inventory) * close
                fee = amt * taker_fee
                realized += short_proceeds.sum() - amt - fee
                fees += fee
                cash -= amt + fee
            long_qty[:] = 0.0
            long_cost[:] = 0.0
            short_qty[:] = 0.0
            short_proceeds[:] = 0.0
            inventory = 0.0
            stopped = True
            break

    end_price = float(c[-1])
    if inventory > 0:
        amt = end_price * inventory
        fee = amt * taker_fee
        realized += (amt - fee) - long_cost.sum()
        fees += fee
        cash += amt - fee
    elif inventory < 0:
        amt = abs(inventory) * end_price
        fee = amt * taker_fee
        realized += short_proceeds.sum() - amt - fee
        fees += fee
        cash -= amt + fee

    net_pnl = cash - capital
    equity = np.array(equity)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak)) if len(equity) else 0.0
    return _wrap_result(
        {
            "start_price": float(o[0]),
            "end_price": end_price,
            "session_move_pct": float((h.max() - l.min()) / o[0] * 100),
            "buy_hold_pnl_pct": float((end_price / o[0] - 1) * 100),
            "net_pnl": net_pnl,
            "net_pnl_pct": net_pnl / capital * 100,
            "max_dd_pct": max_dd * 100,
            "max_inv_notional": max_inv,
            "max_short_notional": max_short,
            "avg_inv_notional": (inv_sum / inv_n) if inv_n else 0.0,
        },
        n_buys, n_sells, round_trips, fees, funding_total, stopped,
    )
