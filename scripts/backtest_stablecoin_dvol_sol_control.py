"""Control test for SOL C7 + stablecoin/DVOL top features."""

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
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy, metrics  # noqa: E402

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


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat(
        [sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv],
        axis=1,
    )

    perm = sol.copy()
    rng = np.random.default_rng(7)
    for c in NEW_TOP:
        vals = perm[c].to_numpy().copy()
        rng.shuffle(vals)
        perm[c] = vals

    variants = [
        ("C7", sol, TAKER_C7),
        ("C7+NEW_TOP", sol, TAKER_C7 + NEW_TOP),
        ("C7+permuted_NEW", perm, TAKER_C7 + NEW_TOP),
    ]
    for label, data, extra in variants:
        dep, df = fixed_ml_deploy(data, BASE_FEATURES + extra)
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        print(
            f"  {label:18s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
