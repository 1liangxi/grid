"""All-session grid + early-stop vs current-entry grid + early-stop.

This tests whether the entry model is even necessary, or whether the real
value is in running the grid and killing bad sessions early.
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

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def simulate_with_early_stop(df: pd.DataFrame, dep: np.ndarray, symbol: str) -> np.ndarray:
    df1m = load_1m(symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    dep_idx = df.index[dep & m]
    rets = df["ret"].to_numpy().copy()
    kills = 0
    for i in dep_idx:
        r = df.loc[i]
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
        kt = kill_time(sub, float(r["rng72"]), 12, 1.5, 0.80)
        if kt is None:
            continue
        sub_until = sub[sub["ts_utc"] <= kt]
        if len(sub_until) < 60:
            continue
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub_until),
            CAP,
            NL,
            rp,
            MAKER_FEE,
            TAKER_FEE,
            FUNDING,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode="both_pay",
            lock_levels=6,
            disaster_buffer=0.06,
        )
        rets[i] = res["net_pnl_pct"] / 100.0
        kills += 1
    return rets


def summarize(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    win = float((r > 0).mean() * 100) if len(r) else np.nan
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    n_dep = int((dep & m).sum())
    print(
        f"  {label:28s}: cum={cum:+8.2f}% win={win:4.0f}% "
        f"false_ret={false_cum:+8.2f}% n={n_dep}"
    )


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = prepare(sym, btc)
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        all_dep = np.zeros(len(df), dtype=bool)
        all_dep[m] = True

        if sym == "SOLUSDT":
            current_dep, _ = sol_ml_deploy(df)
        else:
            current_dep, _ = eth_cross_deploy(df)

        print(f"\n=== {sym}: entry model vs all sessions ===", flush=True)
        summarize(df, all_dep, df["ret"].to_numpy(), "all sessions full")
        summarize(df, current_dep, df["ret"].to_numpy(), "current entry full")

        all_early = simulate_with_early_stop(df, all_dep, sym)
        current_early = simulate_with_early_stop(df, current_dep, sym)
        summarize(df, all_dep, all_early, "all sessions + early stop")
        summarize(df, current_dep, current_early, "current entry + early stop")

        years = {}
        for y in TEST_YEARS:
            idx = (df["year"] == y).to_numpy() & all_dep
            r = all_early[idx]
            years[y] = round(float((1 + r).prod() - 1) * 100 if len(r) else 0.0, 2)
        print(f"  all+early years: {years}")

    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
