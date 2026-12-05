"""Model robustness for SOL C7 + stablecoin/DVOL candidate."""

from __future__ import annotations

import os
import sys
import time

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
    new_all = list(sc.columns) + list(dv.columns)
    variants = [
        ("C7", TAKER_C7),
        ("C7+NEW_TOP", TAKER_C7 + NEW_TOP),
        ("C7+NEW_ALL", TAKER_C7 + new_all),
    ]
    configs = [
        ("conservative", dict(max_depth=3, min_samples_leaf=40, max_iter=200)),
        ("baseline", dict(max_depth=4, min_samples_leaf=20, max_iter=300)),
        ("flexible", dict(max_depth=5, min_samples_leaf=10, max_iter=300)),
    ]
    for label, extra in variants:
        print(f"\n=== {label} ===", flush=True)
        for cname, cfg in configs:
            dep, df = fixed_ml_deploy(sol, BASE_FEATURES + extra, **cfg)
            rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
            m = metrics(df, dep, rets)
            print(
                f"  {cname:12s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
                f"n={m['n']} years={m['years']}",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
