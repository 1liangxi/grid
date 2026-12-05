"""Yearly breakdown for ETH fixed kill min_hours=8 vs min_hours=12."""

from __future__ import annotations

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_minhours import early_returns_for_min_hours  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402


def year_ret(df, dep, rets, year):
    idx = (df["year"] == year).to_numpy() & dep
    r = rets[idx]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    btc = load_cached("BTCUSDT")
    df = prepare("ETHUSDT", btc)
    dep, _ = eth_cross_deploy(df)
    r8 = early_returns_for_min_hours(df, dep, "ETHUSDT", 8)
    r12 = early_returns_for_min_hours(df, dep, "ETHUSDT", 12)
    print("year  min8  min12")
    for y in TEST_YEARS:
        print(f"{y}  {year_ret(df, dep, r8, y):+.2f}  {year_ret(df, dep, r12, y):+.2f}")


if __name__ == "__main__":
    main()
