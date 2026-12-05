"""Detailed yearly comparison for SOL current vs +fees, with early stop."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_activity_earlystop_sol_eth import (
    early_stop,
    ml_deploy,
)
from backtest_calm_ml import FEATURES, overlay  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, add_funding_features, load_funding_series  # noqa: E402
from backtest_chain_all_features_auc import activity_features  # noqa: E402
from backtest_final_compare import load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
TEST_YEARS = (2023, 2024, 2025, 2026)


def year_cum(df: pd.DataFrame, rets: np.ndarray, dep: np.ndarray, year: int) -> float:
    idx = (df["year"] == year).to_numpy() & dep
    r = rets[idx]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    df = prepare("SOLUSDT", btc)
    af = activity_features("SOLUSDT", btc).reset_index(drop=True)
    df = pd.concat([df.reset_index(drop=True), af], axis=1)

    base_feats = FEATURES + FUND_ALL
    fee_feats = [c for c in af.columns if c.startswith("fee_")]
    current_dep, _ = sol_ml_deploy(df)
    fee_dep = ml_deploy(df, base_feats + fee_feats)

    current_early = early_stop(df, current_dep, "SOLUSDT")
    fee_early = early_stop(df, fee_dep, "SOLUSDT")

    print("year  current_full  current_early  fee_full  fee_early  n_current  n_fee")
    for y in TEST_YEARS:
        n_c = int(((df["year"] == y).to_numpy() & current_dep).sum())
        n_f = int(((df["year"] == y).to_numpy() & fee_dep).sum())
        print(
            f"{y}  "
            f"{year_cum(df, df['ret'].to_numpy(), current_dep, y):+10.2f}  "
            f"{year_cum(df, current_early, current_dep, y):+12.2f}  "
            f"{year_cum(df, df['ret'].to_numpy(), fee_dep, y):+8.2f}  "
            f"{year_cum(df, fee_early, fee_dep, y):+8.2f}  "
            f"{n_c:8d}  {n_f:6d}"
        )
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
