"""Nested validation for SOL/ETH early-stop parameters.

For each test year, the early-stop rule is selected only on the previous two
years, then applied blind to the test year.
"""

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
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)
TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
NEW_TOP = ["dvol_ratio", "sc_reserve", "dvol_spread"]


def full_sol_table() -> pd.DataFrame:
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat([sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
    dep, df = fixed_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + NEW_TOP)
    return df[["start", "rng72"]].assign(dep=dep).reset_index(drop=True)


def full_eth_table() -> pd.DataFrame:
    btc = load_cached("BTCUSDT")
    eth = prepare("ETHUSDT", btc)
    raw, df = eth_cross_deploy(eth)
    dep = raw & (df["pos10"] <= 0.90).to_numpy()
    return df[["start", "rng72"]].assign(dep=dep).reset_index(drop=True)


def simulate_rows(table, df1m, symbol, years, min_hours, range_mult, er_thr):
    rets = []
    rows = table[table["start"].dt.year.isin(years) & table["dep"]]
    for _, r in rows.iterrows():
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
        kt = kill_time(sub, float(r["rng72"]), min_hours, range_mult, er_thr)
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
        rets.append(res["net_pnl_pct"] / 100.0)
    return rets


def main() -> None:
    t0 = time.time()
    sol = full_sol_table().copy()
    eth = full_eth_table().copy()
    sol["year"] = sol["start"].dt.year
    eth["year"] = eth["start"].dt.year
    sol_1m = load_1m("SOLUSDT")
    eth_1m = load_1m("ETHUSDT")

    sol_grid = [
        (12, 1.25, 0.80),
        (12, 1.25, 0.75),
        (12, 1.50, 0.80),
        (14, 1.25, 0.80),
        (10, 1.25, 0.80),
    ]
    eth_grid = [
        (8, 1.25, 0.70),
        (8, 1.25, 0.75),
        (8, 1.50, 0.70),
        (6, 1.25, 0.70),
        (10, 1.25, 0.70),
    ]
    for sym, table, df1m, grid in (
        ("SOLUSDT", sol, sol_1m, sol_grid),
        ("ETHUSDT", eth, eth_1m, eth_grid),
    ):
        print(f"\n=== {sym}: nested early-stop validation ===", flush=True)
        all_test_rets = []
        chosen = {}
        for ty in TEST_YEARS:
            train_years = [y for y in TEST_YEARS if y < ty]
            if not train_years:
                best, best_c = grid[0], 0.0
            else:
                best, best_c = None, -10**9
                for params in grid:
                    rr = simulate_rows(table, df1m, sym, train_years, *params)
                    if not rr:
                        continue
                    c = float((1 + np.array(rr)).prod() - 1)
                    if c > best_c:
                        best, best_c = params, c
            if best is None:
                best = grid[0]
            chosen[ty] = best
            rr_test = simulate_rows(table, df1m, sym, [ty], *best)
            all_test_rets.extend(rr_test)
            year_cum = float((1 + np.array(rr_test)).prod() - 1) * 100 if rr_test else 0.0
            print(
                f"  {ty}: selected {best} train_cum={best_c*100:+.2f}% -> "
                f"test={year_cum:+.2f}% n={len(rr_test)}",
                flush=True,
            )
        total = float((1 + np.array(all_test_rets)).prod() - 1) * 100 if all_test_rets else 0.0
        print(f"  TOTAL nested: {total:+.2f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
