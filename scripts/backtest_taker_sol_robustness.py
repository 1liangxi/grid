"""Seed robustness for SOL taker candidates."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_final_compare import load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import (  # noqa: E402
    BASE_FEATURES,
    fixed_ml_deploy,
    metrics,
    nested_ml_deploy,
)


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sol = pd.concat([sol, tf], axis=1)
    taker_cols = list(tf.columns)
    c7 = [
        "buy_share72",
        "net_delta72_share",
        "vol72_sum",
        "imb72_std",
        "ratio72_std",
        "vol24_sum",
        "imb24_std",
    ]
    variants = {
        "base": ("fixed", BASE_FEATURES, 0),
        "C7": ("fixed", BASE_FEATURES + c7, 0),
        "all": ("fixed", BASE_FEATURES + taker_cols, 0),
        "nested_k10": ("nested", taker_cols, 10),
    }
    seeds = (0, 1, 2, 3)
    results = {k: [] for k in variants}

    for seed in seeds:
        for name, (kind, arg, k) in variants.items():
            if kind == "fixed":
                dep, df = fixed_ml_deploy(sol, arg, random_state=seed)
            else:
                dep, df, _ = nested_ml_deploy(sol, arg, k, random_state=seed)
            rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
            m = metrics(df, dep, rets)
            results[name].append((m["cum"], m["false"], m["n"]))
            print(
                f"seed={seed} {name:10s}: cum={m['cum']:+7.2f}% "
                f"false={m['false']:+7.2f}% n={m['n']}",
                flush=True,
            )

    print("\n=== summary ===", flush=True)
    for name, arr in results.items():
        cum = np.array([x[0] for x in arr])
        false = np.array([x[1] for x in arr])
        n = np.array([x[2] for x in arr])
        print(
            f"{name:10s}: cum mean={cum.mean():+7.2f}% min={cum.min():+7.2f}% "
            f"max={cum.max():+7.2f}% | false mean={false.mean():+7.2f}% | "
            f"n mean={n.mean():.0f}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
