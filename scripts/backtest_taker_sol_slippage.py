"""Slippage stress for SOL taker candidates."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import backtest_fixed_kill_re_er_scan as scan_mod  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import (  # noqa: E402
    BASE_FEATURES,
    fixed_ml_deploy,
    metrics,
)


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
    scenarios = [
        ("base", 0.0),
        ("slip2bp", 0.0002),
        ("slip5bp", 0.0005),
        ("slip10bp", 0.0010),
    ]
    for label, feats in variants:
        dep, df = fixed_ml_deploy(sol, feats)
        print(f"\n=== SOL {label} ===", flush=True)
        for sname, sl in scenarios:
            scan_mod.MAKER_FEE = 0.0001 + sl
            scan_mod.TAKER_FEE = 0.0004 + sl
            rets = scan_mod.early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
            m = metrics(df, dep, rets)
            print(
                f"  {sname:8s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
                f"years={m['years']}",
                flush=True,
            )
        scan_mod.MAKER_FEE = 0.0001
        scan_mod.TAKER_FEE = 0.0004
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
