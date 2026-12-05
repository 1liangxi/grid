"""Quick fixed-candidate check for SOL taker features.

The nested test is allowed to pick features every year.  This script checks
small pre-registered sets that match the mechanism, not the blind results.
"""

from __future__ import annotations

import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_final_compare import load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy, metrics  # noqa: E402


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sol = pd.concat([sol, tf], axis=1)

    candidates = {
        "C3_mean_share": ["imb72_mean", "imb24_mean", "buy_share72"],
        "C4_plus_vol": ["imb72_mean", "imb24_mean", "buy_share72", "imb24_std"],
        "C5_plus_z": ["imb72_mean", "imb24_mean", "buy_share72", "imb24_std", "vol24_z168"],
        "C6_plus_trend": [
            "imb72_mean",
            "imb24_mean",
            "buy_share72",
            "imb24_std",
            "ratio24_z168",
            "imb24_trend",
        ],
        "C7_blind_top": [
            "buy_share72",
            "net_delta72_share",
            "vol72_sum",
            "imb72_std",
            "ratio72_std",
            "vol24_sum",
            "imb24_std",
        ],
    }
    for label, feats in candidates.items():
        dep, df = fixed_ml_deploy(sol, BASE_FEATURES + feats)
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        print(
            f"  {label:16s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
