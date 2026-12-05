"""Integrated portfolio backtest if SOL drops the sc_reserve feature.

Reuses the exact single-pool / trend-exit simulator from
backtest_single_pool_force_trend_exact.py, but replaces the SOL grid event
source with C7 + DVOL_NO_SC instead of C7 + NEW_TOP.
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_single_pool_force_trend_exact import (  # noqa: E402
    grid_events,
    simulate,
    trend_events,
)
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy  # noqa: E402
from backtest_three_coin_portfolio import btc_returns, eth_returns  # noqa: E402
from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402

TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
NO_SC = ["dvol_ratio", "dvol_spread"]


def sol_returns_no_sc() -> pd.DataFrame:
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat(
        [sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv],
        axis=1,
    )
    dep, df = fixed_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + NO_SC)
    rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    return pd.DataFrame(
        {"start": df.loc[m, "start"].to_numpy(), "ret": rets[m], "dep": dep[m]}
    )


def main() -> None:
    t0 = time.time()
    grid = pd.DataFrame(
        grid_events(btc_returns(), 7)
        + grid_events(sol_returns_no_sc(), 3)
        + grid_events(eth_returns(), 3)
    )
    trend_list, daily_by_coin = trend_events()
    trend = pd.DataFrame(trend_list)
    events = pd.concat([grid, trend], ignore_index=True)
    events["kind_rank"] = events["kind"].map({"grid": 0, "trend": 1})
    events = events.sort_values(["start", "kind_rank"]).reset_index(drop=True)
    cum, dd, accepted, total = simulate(events, daily_by_coin)
    print(f"grid={len(grid)} trend={len(trend)} total={len(events)}", flush=True)
    print(
        f"\nno-sc integrated single-pool forced-trend: cum={cum:+.2f}% "
        f"dd={dd:.2f}% accepted={accepted}/{total}",
        flush=True,
    )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
