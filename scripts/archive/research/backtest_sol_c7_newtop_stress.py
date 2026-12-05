"""Slippage and compounded drawdown stress for SOL C7 + NEW_TOP."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import backtest_fixed_kill_re_er_scan as scan_mod  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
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


def max_drawdown_from_rets(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> float:
    m = np.isin(df["year"].to_numpy(), (2023, 2024, 2025, 2026))
    r = rets[dep & m]
    equity = (1 + r).cumprod()
    if len(equity) == 0:
        return 0.0
    peak = np.maximum.accumulate(equity)
    return float(np.max((peak - equity) / peak) * 100)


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
    dep, df = fixed_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + NEW_TOP)

    scenarios = [
        ("base", 0.0),
        ("slip2bp", 0.0002),
        ("slip5bp", 0.0005),
        ("slip10bp", 0.0010),
        ("slip20bp", 0.0020),
    ]
    print("=== SOL C7+NEW_TOP slippage stress ===", flush=True)
    for name, sl in scenarios:
        scan_mod.MAKER_FEE = 0.0001 + sl
        scan_mod.TAKER_FEE = 0.0004 + sl
        rets = scan_mod.early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        dd = max_drawdown_from_rets(df, dep, rets)
        print(
            f"  {name:8s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"dd={dd:.1f}% n={m['n']} years={m['years']}",
            flush=True,
        )
        scan_mod.MAKER_FEE = 0.0001
        scan_mod.TAKER_FEE = 0.0004

    print("\n=== SOL C7+NEW_TOP leverage scenarios ===", flush=True)
    scan_mod.MAKER_FEE = 0.0001
    scan_mod.TAKER_FEE = 0.0004
    base_rets = scan_mod.early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
    m = np.isin(df["year"].to_numpy(), (2023, 2024, 2025, 2026))
    for lev in (0.5, 1.0, 1.5, 2.0):
        rets = base_rets.copy()
        rets[dep & m] = base_rets[dep & m] * lev
        mm = metrics(df, dep, rets)
        dd = max_drawdown_from_rets(df, dep, rets)
        print(
            f"  lev={lev:.1f}x: cum={mm['cum']:+7.2f}% dd={dd:.1f}% "
            f"years={mm['years']}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
