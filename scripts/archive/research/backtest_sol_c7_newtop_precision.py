"""Precision/coverage summary for SOL C7+NEW_TOP."""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy  # noqa: E402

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
TEST_YEARS = (2023, 2024, 2025, 2026)


def main() -> None:
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat(
        [sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv],
        axis=1,
    )
    dep, df = fixed_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + NEW_TOP)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    prec = float(df.loc[depm, "calm"].mean() * 100) if depm.sum() else 0.0
    true = (df["calm"] == 1).to_numpy()
    coverage = float((depm & true).sum() / (m & true).sum() * 100)
    stop_rate = float(df.loc[depm, "stopped"].mean() * 100) if depm.sum() else 0.0
    print(f"deployed={int(depm.sum())} precision={prec:.1f}% coverage={coverage:.1f}% stop_rate={stop_rate:.1f}%")


if __name__ == "__main__":
    main()
