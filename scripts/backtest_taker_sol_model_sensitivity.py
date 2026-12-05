"""Model hyperparameter sensitivity for SOL taker candidates."""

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
    all_cols = list(tf.columns)
    c7 = [
        "buy_share72",
        "net_delta72_share",
        "vol72_sum",
        "imb72_std",
        "ratio72_std",
        "vol24_sum",
        "imb24_std",
    ]
    variants = [
        ("base", BASE_FEATURES),
        ("C7", BASE_FEATURES + c7),
        ("all", BASE_FEATURES + all_cols),
    ]
    configs = [
        ("conservative", dict(max_depth=3, min_samples_leaf=40, max_iter=200)),
        ("baseline", dict(max_depth=4, min_samples_leaf=20, max_iter=300)),
        ("flexible", dict(max_depth=5, min_samples_leaf=10, max_iter=300)),
    ]
    for label, feats in variants:
        print(f"\n=== {label} ===", flush=True)
        for cname, cfg in configs:
            dep, df = fixed_ml_deploy(sol, feats, **cfg)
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
