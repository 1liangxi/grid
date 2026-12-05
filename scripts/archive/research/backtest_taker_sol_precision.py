"""Precision/coverage summary for SOL taker candidates."""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_final_compare import load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)


def main() -> None:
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
    m = sol["year"].isin(TEST_YEARS).to_numpy()
    true = (sol["calm"] == 1).to_numpy()
    print(f"true calm sessions in blind sample: {int((m & true).sum())}")
    for label, feats in variants:
        dep, df = fixed_ml_deploy(sol, feats)
        depm = m & dep
        prec = float(sol.loc[depm, "calm"].mean() * 100) if depm.sum() else 0.0
        coverage = float((depm & true).sum() / (m & true).sum() * 100)
        print(
            f"  {label:5s}: deployed={int(depm.sum()):3d} "
            f"P(calm|deploy)={prec:4.1f}% coverage={coverage:4.1f}%"
        )


if __name__ == "__main__":
    main()
