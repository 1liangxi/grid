"""Early-stop parameter sensitivity for SOL base vs C7 taker entry."""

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
    ]
    configs = [
        ("current", 12, 1.25, 0.80),
        ("min10", 10, 1.25, 0.80),
        ("min14", 14, 1.25, 0.80),
        ("rng1.5", 12, 1.50, 0.80),
        ("er0.75", 12, 1.25, 0.75),
        ("er0.85", 12, 1.25, 0.85),
    ]
    for label, feats in variants:
        dep, df = fixed_ml_deploy(sol, feats)
        print(f"\n=== {label} ===", flush=True)
        for cname, min_hours, rm, er in configs:
            rets = early_returns_for_params(df, dep, "SOLUSDT", min_hours, rm, er)
            m = metrics(df, dep, rets)
            print(
                f"  {cname:8s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
                f"years={m['years']}",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
