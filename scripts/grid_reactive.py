"""Reactive grid engine: continuous trading with breakout freeze (zombie).

Third paradigm vs entry-prediction: no forecasting.  The grid runs at all
times; when price breaks out of the anchor band by `break_pct`, all inventory
is closed and the grid freezes; when price returns within `resume_pct` of the
anchor, the grid re-activates re-anchored at the current price.

API mirrors run_neutral_lockdown (dict result) so it can drop into the same
backtest harness.
"""

from __future__ import annotations

import numpy as np


def run_reactive_grid(
    wk,
    capital: float,
    n_levels: int,
    range_pct: float,
    maker_fee: float,
    taker_fee: float,
    hourly_funding: float = 0.0,
    skip_band: float = 0.25,
    funding_mode: str = "both_pay",
    break_pct: float = 0.03,
    resume_pct: float = 0.01,
    lock_levels: int = 6,
) -> dict:
    """One-way neutral grid with breakout freeze + re-anchor.

    States: 'active' (grid trading) or 'frozen' (flat, waiting to resume).
    Frozen entry happens only after price comes back within resume_pct.
    """
    o, h, l, c, ts = wk["o"], wk["h"], wk["l"], wk["c"], wk["ts_ms"]
    start_price = wk["start_price"]
    q = capital / n_levels / start_price

    anchor = start_price
    state = "active"
    buy_levels, sell_levels, lv, lower, upper, band = _levels(
        anchor, n_levels, range_pct, None, skip_band)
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
    prev = start_price
    last_funding_hour = None

    def close_all(price: float, taker: float):
        nonlocal cash, realized, fees, inventory
        if inventory > 0:
            amt = price * inventory
            fee = amt * taker
            realized += (amt - fee) - long_cost.sum()
            fees += fee
            cash += amt - fee
        elif inventory < 0:
            amt = abs(inventory) * price
            fee = amt * taker
            realized += short_proceeds.sum() - amt - fee
            fees += fee
            cash -= amt + fee
        long_qty[:] = 0.0
        long_cost[:] = 0.0
        short_qty[:] = 0.0
        short_proceeds[:] = 0.0
        inventory = 0.0

    for t in range(len(c)):
        lo, hi, close = l[t], h[t], c[t]
        if state == "active":
            dev = close / anchor - 1
            if abs(dev) > break_pct:
                close_all(close, taker_fee)
                state = "frozen"
            else:
                long_locked = inventory >= lock_levels * q
                short_locked = inventory <= -lock_levels * q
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
        else:  # frozen: wait for price to come back
            dev = close / anchor - 1
            if abs(dev) < resume_pct:
                anchor = close
                buy_levels, sell_levels, lv, lower, upper, band = _levels(
                    anchor, n_levels, range_pct, None, skip_band)
                state = "active"

        prev = close
        ts_now = ts[t]
        if hourly_funding and ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            pay = abs(inventory) * close * hourly_funding if funding_mode == "both_pay" \
                else inventory * close * hourly_funding
            cash -= pay
            funding_total += pay

    end_price = float(c[-1])
    if inventory:
        close_all(end_price, taker_fee)
    net_pnl = cash - capital
    return {
        "start_price": float(o[0]),
        "end_price": end_price,
        "session_move_pct": float((h.max() - l.min()) / o[0] * 100),
        "buy_hold_pnl_pct": float((end_price / o[0] - 1) * 100),
        "net_pnl": net_pnl,
        "net_pnl_pct": net_pnl / capital * 100,
        "max_dd_pct": 0.0,
        "max_inv_notional": 0.0,
        "max_short_notional": 0.0,
        "avg_inv_notional": 0.0,
        "n_buys": n_buys, "n_sells": n_sells,
        "round_trips": round_trips, "fees": fees,
        "funding_total": funding_total, "stopped": stopped,
    }


def run_reanchor_grid(
    wk,
    capital: float,
    n_levels: int,
    range_pct: float,
    maker_fee: float,
    taker_fee: float,
    hourly_funding: float = 0.0,
    skip_band: float = 0.25,
    funding_mode: str = "both_pay",
    reanchor_pct: float = 0.02,
    lock_levels: int = 6,
    max_reanchors: int | None = None,
) -> dict:
    """Neutral grid that re-anchors to the current price when it drifts.

    Keeps the grid centred on the price so a drifting range keeps oscillating
    through the levels.  On re-anchor all inventory is closed (taker) and the
    grid is rebuilt around the current price.
    """
    o, h, l, c, ts = wk["o"], wk["h"], wk["l"], wk["c"], wk["ts_ms"]
    start_price = wk["start_price"]
    q = capital / n_levels / start_price
    anchor = start_price
    buy_levels, sell_levels, lv, lower, upper, band = _levels(
        anchor, n_levels, range_pct, None, skip_band)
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
    n_reanchor = 0
    reanchor_pnl = 0.0
    prev = start_price
    last_funding_hour = None

    def close_all(price: float):
        nonlocal cash, realized, fees, inventory, reanchor_pnl
        if inventory > 0:
            amt = price * inventory
            fee = amt * taker_fee
            pnl = (amt - fee) - long_cost.sum()
            realized += pnl
            reanchor_pnl += pnl
            fees += fee
            cash += amt - fee
        elif inventory < 0:
            amt = abs(inventory) * price
            fee = amt * taker_fee
            pnl = short_proceeds.sum() - amt - fee
            realized += pnl
            reanchor_pnl += pnl
            fees += fee
            cash -= amt + fee
        long_qty[:] = 0.0
        long_cost[:] = 0.0
        short_qty[:] = 0.0
        short_proceeds[:] = 0.0
        inventory = 0.0

    for t in range(len(c)):
        lo, hi, close = l[t], h[t], c[t]
        if abs(close / anchor - 1) > reanchor_pct:
            close_all(close)
            anchor = close
            buy_levels, sell_levels, lv, lower, upper, band = _levels(
                anchor, n_levels, range_pct, None, skip_band)
            n_reanchor += 1
            if max_reanchors is not None and n_reanchor >= max_reanchors:
                close_all(close)
                stopped = True
                break
        long_locked = inventory >= lock_levels * q
        short_locked = inventory <= -lock_levels * q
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
        ts_now = ts[t]
        if hourly_funding and ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            pay = abs(inventory) * close * hourly_funding if funding_mode == "both_pay" \
                else inventory * close * hourly_funding
            cash -= pay
            funding_total += pay

    end_price = float(c[-1])
    if inventory:
        close_all(end_price)
    net_pnl = cash - capital
    return {
        "start_price": float(o[0]),
        "end_price": end_price,
        "session_move_pct": float((h.max() - l.min()) / o[0] * 100),
        "buy_hold_pnl_pct": float((end_price / o[0] - 1) * 100),
        "net_pnl": net_pnl,
        "net_pnl_pct": net_pnl / capital * 100,
        "max_dd_pct": 0.0,
        "max_inv_notional": 0.0,
        "max_short_notional": 0.0,
        "avg_inv_notional": 0.0,
        "n_buys": n_buys, "n_sells": n_sells,
        "round_trips": round_trips, "fees": fees,
        "funding_total": funding_total, "stopped": stopped,
        "n_reanchor": n_reanchor,
        "reanchor_pnl": reanchor_pnl,
    }


def _levels(start_price, n_levels, range_pct, levels, skip_band):
    if levels is not None:
        lv = np.asarray(levels, dtype=float)
    else:
        lv = np.linspace(start_price * (1 - range_pct),
                         start_price * (1 + range_pct), n_levels)
    band = (lv[1] - lv[0]) * skip_band
    buy_levels = {i for i, x in enumerate(lv) if x < start_price - band}
    sell_levels = {i for i, x in enumerate(lv) if x > start_price + band}
    return buy_levels, sell_levels, lv, lv[0], lv[-1], band
