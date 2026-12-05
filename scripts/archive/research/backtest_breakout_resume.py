"""Session breakout-clear / re-entry grid strategy."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_three_coin_funding_stress import btc_table, eth_table, sol_table  # noqa: E402
from backtest_early_stop_sol_eth import load_1m  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)


def run_breakout_resume(
    sub,
    capital=CAP,
    n_levels=NL,
    range_pct=0.04,
    maker_fee=MAKER_FEE,
    taker_fee=TAKER_FEE,
    hourly_funding=FUNDING,
    skip_band=0.25,
    lock_levels=6,
    break_buffer=0.0,
    resume_buffer=0.0,
):
    o = sub["open"].to_numpy(dtype=float)
    h = sub["high"].to_numpy(dtype=float)
    l = sub["low"].to_numpy(dtype=float)
    c = sub["close"].to_numpy(dtype=float)
    ts = sub["ts_utc"].astype("int64").to_numpy() // 10**6
    start_price = float(o[0])
    lower = start_price * (1 - range_pct)
    upper = start_price * (1 + range_pct)
    levels = np.linspace(lower, upper, n_levels)
    band = (levels[1] - levels[0]) * skip_band
    buy_levels = {i for i, x in enumerate(levels) if x < start_price - band}
    sell_levels = {i for i, x in enumerate(levels) if x > start_price + band}
    q = capital / n_levels / start_price
    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    cash = capital
    inventory = 0.0
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    trips = 0
    n_buys = 0
    n_sells = 0
    state = "active"
    breakouts = 0
    resumes = 0
    prev = start_price
    last_funding_hour = None
    equity = []

    def close_all(price):
        nonlocal cash, realized, fees, inventory
        if inventory > 0:
            amt = price * inventory
            fee = amt * taker_fee
            realized += (amt - fee) - long_cost.sum()
            fees += fee
            cash += amt - fee
        elif inventory < 0:
            amt = abs(inventory) * price
            fee = amt * taker_fee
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
            if close < lower * (1 - break_buffer) or close > upper * (1 + break_buffer):
                close_all(close)
                state = "frozen"
                breakouts += 1
            else:
                long_locked = inventory >= lock_levels * q
                short_locked = inventory <= -lock_levels * q
                for i in range(n_levels):
                    if not (lo <= levels[i] < prev):
                        continue
                    if i + 1 < n_levels and short_qty[i + 1] > 0:
                        amt = levels[i] * q
                        fee = amt * maker_fee
                        cash -= amt + fee
                        fees += fee
                        realized += short_proceeds[i + 1] - amt - fee
                        short_qty[i + 1] = 0.0
                        short_proceeds[i + 1] = 0.0
                        inventory += q
                        trips += 1
                        n_buys += 1
                        continue
                    if long_qty[i] == 0 and i in buy_levels and not long_locked:
                        amt = levels[i] * q
                        fee = amt * maker_fee
                        cash -= amt + fee
                        fees += fee
                        long_qty[i] = q
                        long_cost[i] = amt
                        inventory += q
                        n_buys += 1
                for i in range(1, n_levels):
                    if not (lo < levels[i] <= hi):
                        continue
                    if long_qty[i - 1] > 0:
                        amt = levels[i] * q
                        fee = amt * maker_fee
                        cash += amt - fee
                        fees += fee
                        realized += (amt - fee) - long_cost[i - 1]
                        long_qty[i - 1] = 0.0
                        long_cost[i - 1] = 0.0
                        inventory -= q
                        trips += 1
                        n_sells += 1
                        continue
                    if short_qty[i] == 0 and i in sell_levels and not short_locked:
                        amt = levels[i] * q
                        fee = amt * maker_fee
                        cash += amt - fee
                        fees += fee
                        short_qty[i] = q
                        short_proceeds[i] = amt - fee
                        inventory -= q
                        n_sells += 1
        else:
            # frozen: wait for close to return inside the original range
            if close >= lower * (1 + resume_buffer) and close <= upper * (1 - resume_buffer):
                state = "active"
                resumes += 1

        prev = close
        equity.append(cash + inventory * close)
        ts_now = ts[t]
        if hourly_funding and ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            pay = abs(inventory) * close * hourly_funding
            cash -= pay
            funding_total += pay

    if inventory != 0:
        close_all(float(c[-1]))
    net_pnl = cash - capital
    eq = np.array(equity)
    peak = np.maximum.accumulate(eq)
    max_dd = float(np.max((peak - eq) / peak)) if len(eq) else 0.0
    return {
        "ret": net_pnl / capital,
        "max_dd": max_dd,
        "breakouts": breakouts,
        "resumes": resumes,
        "trips": trips,
        "fees": fees,
        "funding": funding_total,
    }


def simulate(table, df1m, duration_days):
    rets = []
    breakouts = 0
    resumes = 0
    for _, r in table[table["dep"]].iterrows():
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=duration_days))
        ]
        if len(sub) < (1000 if duration_days == 7 else 500):
            continue
        width = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_breakout_resume(sub, range_pct=width)
        rets.append(res["ret"])
        breakouts += res["breakouts"]
        resumes += res["resumes"]
    return np.array(rets), breakouts, resumes


def print_metrics(name, r):
    if len(r) == 0:
        print(f"{name}: no returns")
        return
    cum = float((1 + r).prod() - 1) * 100
    eq = (1 + r).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100)
    print(f"{name:20s}: cum={cum:+7.2f}% dd={dd:4.2f}% n={len(r)}")


def main() -> None:
    t0 = time.time()
    btc_tab = btc_table().rename(columns={"week_start": "start"}).copy()
    sol_tab = sol_table().copy()
    eth_tab = eth_table().copy()
    btc_1m = load_btc_1m()
    sol_1m = load_1m("SOLUSDT")
    eth_1m = load_1m("ETHUSDT")
    for name, table, df1m, dur in (
        ("BTC", btc_tab, btc_1m, 7),
        ("SOL", sol_tab, sol_1m, 3),
        ("ETH", eth_tab, eth_1m, 3),
    ):
        r, bo, re = simulate(table, df1m, dur)
        print(f"\n=== {name} breakout/resume ===", flush=True)
        print_metrics(name, r)
        print(f"  breakouts={bo} resumes={re}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
