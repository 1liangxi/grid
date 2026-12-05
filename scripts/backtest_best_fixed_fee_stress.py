"""Fee/slippage stress test for current best fixed-kill configurations."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import backtest_fixed_kill_re_er_scan as scan_mod  # noqa: E402
from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> tuple[float, float]:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    return cum, false_cum


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    configs = [
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ]
    scenarios = [
        ("base", 0.0),
        ("slippage 2bp", 0.0002),
        ("slippage 5bp", 0.0005),
        ("slippage 10bp", 0.0010),
    ]
    for sym, min_hours, rm, er in configs:
        print(f"\n=== {sym}: fee/slippage stress ===", flush=True)
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)
        for label, sl in scenarios:
            scan_mod.MAKER_FEE = 0.0001 + sl
            scan_mod.TAKER_FEE = 0.0004 + sl
            rets = scan_mod.early_returns_for_params(df, dep, sym, min_hours, rm, er)
            cum, false_cum = metrics(df, dep, rets)
            print(f"  {label:18s}: cum={cum:+8.2f}% false={false_cum:+8.2f}%", flush=True)
        scan_mod.MAKER_FEE = 0.0001
        scan_mod.TAKER_FEE = 0.0004
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
