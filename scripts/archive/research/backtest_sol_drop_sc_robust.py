"""Robustness check for dropping sc_reserve from the SOL entry feature set.

This is intentionally structured like backtest_stablecoin_dvol_sol_robust.py so
the current frozen candidate is reproduced by the same code path.

Variants:
  C7
  C7 + NEW_TOP           (current: dvol_ratio + sc_reserve + dvol_spread)
  C7 + DVOL_NO_SC        (candidate: dvol_ratio + dvol_spread)
  C7 + NEW_ALL           (all stablecoin/DVOL features, for reference)

Checks:
  * model-complexity neighborhood
  * random-seed stability
  * slippage stress
  * permutation control for DVOL_NO_SC features
"""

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
from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402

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
NO_SC = ["dvol_ratio", "dvol_spread"]


def max_drawdown_from_rets(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> float:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    if len(r) == 0:
        return 0.0
    equity = (1 + r).cumprod()
    peak = np.maximum.accumulate(equity)
    return float(np.max((peak - equity) / peak) * 100)


def print_row(tag: str, df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> None:
    m = metrics(df, dep, rets)
    dd = max_drawdown_from_rets(df, dep, rets)
    print(
        f"  {tag:18s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
        f"dd={dd:4.1f}% n={m['n']} years={m['years']}",
        flush=True,
    )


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
    variants = [
        ("current_sc", TAKER_C7 + NEW_TOP),
        ("no_sc", TAKER_C7 + NO_SC),
    ]

    print("=== model complexity neighborhood ===", flush=True)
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
            print_row(cname, df, dep, rets)

    print("\n=== random-seed stability (baseline complexity) ===", flush=True)
    for label, extra in variants:
        print(f"\n=== {label} ===", flush=True)
        for seed in (1, 2, 3):
            dep, df = fixed_ml_deploy(sol, BASE_FEATURES + extra, random_state=seed)
            rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
            print_row(f"seed={seed}", df, dep, rets)

    print("\n=== slippage stress ===", flush=True)
    scan_mod = sys.modules["backtest_fixed_kill_re_er_scan"]
    baseline_deploy = {}
    for label, extra in variants:
        dep, df = fixed_ml_deploy(sol, BASE_FEATURES + extra)
        baseline_deploy[label] = (df, dep)
    for name, sl in (
        ("base", 0.0),
        ("slip5bp", 0.0005),
        ("slip10bp", 0.0010),
        ("slip20bp", 0.0020),
    ):
        print(f"\n=== {name} ===", flush=True)
        scan_mod.MAKER_FEE = 0.0001 + sl
        scan_mod.TAKER_FEE = 0.0004 + sl
        for label, (df, dep) in baseline_deploy.items():
            rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
            print_row(label, df, dep, rets)
        scan_mod.MAKER_FEE = 0.0001
        scan_mod.TAKER_FEE = 0.0004

    print("\n=== permutation control for DVOL_NO_SC features ===", flush=True)
    perm = sol.copy()
    rng = np.random.default_rng(7)
    for c in NO_SC:
        vals = perm[c].to_numpy().copy()
        rng.shuffle(vals)
        perm[c] = vals
    dep, df = fixed_ml_deploy(perm, BASE_FEATURES + TAKER_C7 + NO_SC)
    rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
    print_row("permuted_DVOL_NO_SC", df, dep, rets)

    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
