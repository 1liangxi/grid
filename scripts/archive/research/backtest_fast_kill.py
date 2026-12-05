"""Minute-level fast kill for SOL/ETH sessions."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_three_coin_funding_stress import eth_table, sol_table  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)


def fast_kill_time(sub: pd.DataFrame, lookback_min: int, threshold: float) -> pd.Timestamp | None:
    closes = sub["close"].to_numpy()
    ts = sub["ts_utc"].to_numpy()
    lb = lookback_min
    for i in range(lb, len(closes)):
        ret = closes[i] / closes[i - lb] - 1
        if abs(ret) >= threshold:
            return pd.Timestamp(ts[i])
    return None


def simulate(table, df1m, symbol, lookback_min, threshold, use_hourly, hourly_params):
    rets = np.full(len(table), np.nan)
    for idx, r in table[table["dep"]].iterrows():
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
        kt = None
        if lookback_min is not None:
            kt = fast_kill_time(sub, lookback_min, threshold)
        if kt is None and use_hourly:
            kt = kill_time(sub, float(r["rng72"]), *hourly_params)
        if kt is not None:
            sub = sub[sub["ts_utc"] <= kt]
        if len(sub) < 60:
            continue
        width = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub),
            CAP,
            NL,
            width,
            MAKER_FEE,
            TAKER_FEE,
            FUNDING,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode="both_pay",
            lock_levels=6,
            disaster_buffer=0.06,
        )
        rets[idx] = res["net_pnl_pct"] / 100.0
    return rets


def metrics(table, dep, rets):
    m = table["start"].dt.year.isin(TEST_YEARS).to_numpy()
    r = rets[dep & m]
    r = r[np.isfinite(r)]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    eq = (1 + r).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100) if len(eq) else 0.0
    return cum, dd, len(r)


def main() -> None:
    t0 = time.time()
    sol = sol_table().copy()
    eth = eth_table().copy()
    sol["year"] = sol["start"].dt.year
    eth["year"] = eth["start"].dt.year
    sol1m = load_1m("SOLUSDT")
    eth1m = load_1m("ETHUSDT")

    configs = [
        ("baseline_hourly", None, None, True),
        ("fast5_1pct", 5, 0.010, False),
        ("fast5_1.5pct", 5, 0.015, False),
        ("fast10_1pct", 10, 0.010, False),
        ("fast10_1.5pct", 10, 0.015, False),
        ("fast15_1.5pct", 15, 0.015, False),
        ("fast30_2pct", 30, 0.020, False),
    ]
    for sym, table, df1m, hourly in (
        ("SOLUSDT", sol, sol1m, (12, 1.25, 0.80)),
        ("ETHUSDT", eth, eth1m, (8, 1.25, 0.70)),
    ):
        print(f"\n=== {sym} ===", flush=True)
        for name, lb, thr, use_hourly in configs:
            rets = simulate(table, df1m, sym, lb, thr, use_hourly, hourly)
            cum, dd, n = metrics(table, table["dep"].to_numpy(), rets)
            print(
                f"  {name:16s}: cum={cum:+7.2f}% dd={dd:4.2f}% n={n}",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
