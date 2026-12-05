"""Breakout/resume v2: explicit trailing high/low range + confirmation."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_early_stop_sol_eth import load_1m  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from backtest_three_coin_funding_stress import btc_table, eth_table, sol_table  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def run_explicit_range(sub, lower, upper, break_buffer, resume_buffer):
    o = sub["open"].to_numpy(dtype=float)
    h = sub["high"].to_numpy(dtype=float)
    l = sub["low"].to_numpy(dtype=float)
    c = sub["close"].to_numpy(dtype=float)
    ts = sub["ts_utc"].astype("int64").to_numpy() // 10**6
    start_price = float(o[0])
    levels = np.linspace(lower, upper, NL)
    spacing = levels[1] - levels[0]
    band = spacing * 0.25
    buy_levels = {i for i, x in enumerate(levels) if x < start_price - band}
    sell_levels = {i for i, x in enumerate(levels) if x > start_price + band}
    q = CAP / NL / start_price
    long_qty = np.zeros(NL)
    long_cost = np.zeros(NL)
    short_qty = np.zeros(NL)
    short_proceeds = np.zeros(NL)
    cash = CAP
    inventory = 0.0
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    trips = 0
    state = "active"
    breakouts = 0
    resumes = 0
    prev = start_price
    last_funding_hour = None

    def close_all(price):
        nonlocal cash, realized, fees, inventory
        if inventory > 0:
            amt = price * inventory
            fee = amt * TAKER_FEE
            realized += (amt - fee) - long_cost.sum()
            fees += fee
            cash += amt - fee
        elif inventory < 0:
            amt = abs(inventory) * price
            fee = amt * TAKER_FEE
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
                long_locked = inventory >= 6 * q
                short_locked = inventory <= -6 * q
                for i in range(NL):
                    if not (lo <= levels[i] < prev):
                        continue
                    if i + 1 < NL and short_qty[i + 1] > 0:
                        amt = levels[i] * q
                        fee = amt * MAKER_FEE
                        cash -= amt + fee
                        fees += fee
                        realized += short_proceeds[i + 1] - amt - fee
                        short_qty[i + 1] = 0.0
                        short_proceeds[i + 1] = 0.0
                        inventory += q
                        trips += 1
                        continue
                    if long_qty[i] == 0 and i in buy_levels and not long_locked:
                        amt = levels[i] * q
                        fee = amt * MAKER_FEE
                        cash -= amt + fee
                        fees += fee
                        long_qty[i] = q
                        long_cost[i] = amt
                        inventory += q
                for i in range(1, NL):
                    if not (lo < levels[i] <= hi):
                        continue
                    if long_qty[i - 1] > 0:
                        amt = levels[i] * q
                        fee = amt * MAKER_FEE
                        cash += amt - fee
                        fees += fee
                        realized += (amt - fee) - long_cost[i - 1]
                        long_qty[i - 1] = 0.0
                        long_cost[i - 1] = 0.0
                        inventory -= q
                        trips += 1
                        continue
                    if short_qty[i] == 0 and i in sell_levels and not short_locked:
                        amt = levels[i] * q
                        fee = amt * MAKER_FEE
                        cash += amt - fee
                        fees += fee
                        short_qty[i] = q
                        short_proceeds[i] = amt - fee
                        inventory -= q
        else:
            if close >= lower * (1 + resume_buffer) and close <= upper * (1 - resume_buffer):
                state = "active"
                resumes += 1

        prev = close
        ts_now = ts[t]
        if ts_now % 3_600_000 == 0 and ts_now != last_funding_hour:
            last_funding_hour = ts_now
            pay = abs(inventory) * close * FUNDING
            cash -= pay
            funding_total += pay

    if inventory != 0:
        close_all(float(c[-1]))
    return (cash - CAP) / CAP, breakouts, resumes


def range_bounds(df1m, start, lookback_hours, fallback_width):
    lo = start - timedelta(hours=lookback_hours)
    before = df1m[(df1m["ts_cn"] >= lo) & (df1m["ts_cn"] < start)]
    if len(before) < 60:
        price = float(df1m[df1m["ts_cn"] < start]["close"].iloc[-1])
        return price * (1 - fallback_width), price * (1 + fallback_width)
    return float(before["low"].min()), float(before["high"].max())


def simulate(table, df1m, duration_days, lookback_hours, break_buffer, resume_buffer):
    rets = []
    bo = re = 0
    for _, r in table[table["dep"]].iterrows():
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=duration_days))
        ]
        if len(sub) < (1000 if duration_days == 7 else 500):
            continue
        lower, upper = range_bounds(df1m, r["start"], lookback_hours, float(np.clip(r["rng72"], 0.02, 0.06)))
        ret, b, res = run_explicit_range(sub, lower, upper, break_buffer, resume_buffer)
        rets.append(ret)
        bo += b
        re += res
    if not rets:
        return np.array([]), 0, 0
    return np.array(rets), bo, re


def print_result(name, r, bo, re):
    if len(r) == 0:
        print(f"{name}: no returns")
        return
    cum = float((1 + r).prod() - 1) * 100
    eq = (1 + r).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100)
    print(f"{name:24s}: cum={cum:+7.2f}% dd={dd:4.2f}% bo={bo} re={re} n={len(r)}")


def main() -> None:
    t0 = time.time()
    btc_tab = btc_table().rename(columns={"week_start": "start"})
    sol_tab = sol_table()
    eth_tab = eth_table()
    btc_1m = load_btc_1m()
    sol_1m = load_1m("SOLUSDT")
    eth_1m = load_1m("ETHUSDT")
    configs = [
        ("lb72_bb0.5", 72, 0.005, 0.002),
        ("lb48_bb0.5", 48, 0.005, 0.002),
        ("lb24_bb0.5", 24, 0.005, 0.002),
        ("lb72_bb0.2", 72, 0.002, 0.001),
    ]
    for sym, table, df1m, dur in (
        ("BTC", btc_tab, btc_1m, 7),
        ("SOL", sol_tab, sol_1m, 3),
        ("ETH", eth_tab, eth_1m, 3),
    ):
        print(f"\n=== {sym} v2 ===", flush=True)
        for name, lb, bb, rb in configs:
            r, bo, re = simulate(table, df1m, dur, lb, bb, rb)
            print_result(f"{sym}_{name}", r, bo, re)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
