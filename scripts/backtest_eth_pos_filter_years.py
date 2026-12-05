"""Yearly check for ETH pos10 <= 0.90 filter."""

from __future__ import annotations

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402


def year_ret(df, dep, rets, year):
    idx = (df["year"] == year).to_numpy() & dep
    r = rets[idx]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    btc = load_cached("BTCUSDT")
    df = prepare("ETHUSDT", btc)
    cur_dep, _ = eth_cross_deploy(df)
    dep90 = cur_dep & (df["pos10"] <= 0.90).to_numpy()
    r0 = early_returns_for_params(df, cur_dep, "ETHUSDT", 8, 1.25, 0.75)
    r90 = early_returns_for_params(df, dep90, "ETHUSDT", 8, 1.25, 0.75)
    print("year  no_filter  pos90_filter")
    for y in TEST_YEARS:
        print(f"{y}  {year_ret(df, cur_dep, r0, y):+.2f}  {year_ret(df, dep90, r90, y):+.2f}")


if __name__ == "__main__":
    main()
