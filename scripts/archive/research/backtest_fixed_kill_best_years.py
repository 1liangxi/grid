"""Yearly robustness for the best fixed-kill candidates."""

from __future__ import annotations

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402


def year_ret(df, dep, rets, year):
    idx = (df["year"] == year).to_numpy() & dep
    r = rets[idx]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    btc = load_cached("BTCUSDT")
    configs = [
        ("SOLUSDT", 12, 1.5, 0.80, "SOL old"),
        ("SOLUSDT", 12, 1.25, 0.80, "SOL new"),
        ("ETHUSDT", 8, 1.5, 0.80, "ETH old"),
        ("ETHUSDT", 8, 1.25, 0.75, "ETH new"),
    ]
    for sym, min_hours, rm, er, label in configs:
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)
        rets = early_returns_for_params(df, dep, sym, min_hours, rm, er)
        years = {y: year_ret(df, dep, rets, y) for y in TEST_YEARS}
        print(f"{label:8s}: " + "  ".join(f"{y}:{years[y]:+.2f}" for y in TEST_YEARS))


if __name__ == "__main__":
    main()
