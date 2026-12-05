"""Oracle-capture comparison for SOL taker candidates.

Both oracle and candidate use the same 12h / rng72*1.25 / ER>0.80 early-stop
rule, so the comparison isolates the entry signal, not the kill rule.
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import overlay  # noqa: E402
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

    base_dep, base_df = fixed_ml_deploy(sol, BASE_FEATURES)
    c7_dep, c7_df = fixed_ml_deploy(sol, BASE_FEATURES + c7)
    all_dep, all_df = fixed_ml_deploy(sol, BASE_FEATURES + taker_cols)
    n10_dep, n10_df, _ = nested_ml_deploy(sol, taker_cols, 10)

    # Oracle: ex-post calm label, with the same overlay/cooldown logic.
    oracle_dep = overlay(sol, (sol["calm"] == 1).to_numpy())
    oracle_rets = early_returns_for_params(sol, oracle_dep, "SOLUSDT", 12, 1.25, 0.80)
    oracle_m = metrics(sol, oracle_dep, oracle_rets)
    print(f"oracle (same kill): cum={oracle_m['cum']:+.2f}% n={oracle_m['n']}", flush=True)

    for label, df, dep in (
        ("base", base_df, base_dep),
        ("C7", c7_df, c7_dep),
        ("all", all_df, all_dep),
        ("nested_k10", n10_df, n10_dep),
    ):
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        capture = m["cum"] / oracle_m["cum"] * 100 if oracle_m["cum"] else 0.0
        print(
            f"  {label:12s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} capture={capture:4.1f}% years={m['years']}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
