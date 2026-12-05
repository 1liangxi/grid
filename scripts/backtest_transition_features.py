"""Direction-then-convergence features for calm ML."""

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


def add_transition_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["ret10_abs"] = df["ret10"].abs()
    df["ret5_abs"] = df["ret5"].abs()
    df["ret_decay"] = df["ret10_abs"] - df["ret5_abs"]
    df["er_decay"] = df["er5"] - df["er10"]
    df["rng_shrink"] = df["rng5"] / df["rng10"].replace(0, np.nan)
    df["dir_then_calm"] = df["ret10_abs"] / (1.0 + df["er5"])
    df["ret_decay_pos"] = df["ret_decay"].clip(lower=0.0)
    return df


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    trans_cols = [
        "ret10_abs",
        "ret5_abs",
        "ret_decay",
        "er_decay",
        "rng_shrink",
        "dir_then_calm",
        "ret_decay_pos",
    ]
    for sym in ("SOLUSDT", "ETHUSDT"):
        print(f"\n=== {sym}: transition features ===", flush=True)
        df = prepare(sym, btc)
        df = add_transition_features(df)
        tf = build_taker_features(sym, df)
        sc = stablecoin_features(df)
        dv = dvol_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
        variants = [
            ("base", []),
            ("base+trans", trans_cols),
            ("C7+NEW_TOP", TAKER_C7 + NEW_TOP),
            ("C7+NEW_TOP+trans", TAKER_C7 + NEW_TOP + trans_cols),
        ]
        for label, extra in variants:
            dep, out = fixed_ml_deploy(df, BASE_FEATURES + extra)
            if sym == "SOLUSDT":
                rets = early_returns_for_params(out, dep, sym, 12, 1.25, 0.80)
            else:
                rets = early_returns_for_params(out, dep, sym, 8, 1.25, 0.70)
            m = metrics(out, dep, rets)
            print(
                f"  {label:20s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
                f"n={m['n']} years={m['years']}",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
