"""Stress test ETH early-stop candidate 8h / rng72*1.25 / ER>0.70."""

from __future__ import annotations

import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import backtest_fixed_kill_re_er_scan as scan_mod  # noqa: E402
from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402


def metrics(df, dep, rets):
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    years = {}
    for y in TEST_YEARS:
        idx = (df["year"] == y).to_numpy() & dep
        rr = rets[idx]
        years[y] = round(float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0, 2)
    return cum, false_cum, years, int((dep & m).sum())


def max_dd(df, dep, rets):
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    eq = (1 + r).cumprod()
    if len(eq) == 0:
        return 0.0
    return float(np.max((np.maximum.accumulate(eq) - eq) / np.maximum.accumulate(eq)) * 100)


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    df = prepare("ETHUSDT", btc)
    cur_dep, _ = eth_cross_deploy(df)
    dep = cur_dep & (df["pos10"] <= 0.90).to_numpy()
    scenarios = [
        ("base", 0.0),
        ("slip2bp", 0.0002),
        ("slip5bp", 0.0005),
        ("slip10bp", 0.0010),
        ("slip20bp", 0.0020),
    ]
    print("=== ETH candidate kill 8h/1.25/0.70 ===", flush=True)
    base_rets = None
    for name, sl in scenarios:
        scan_mod.MAKER_FEE = 0.0001 + sl
        scan_mod.TAKER_FEE = 0.0004 + sl
        rets = scan_mod.early_returns_for_params(df, dep, "ETHUSDT", 8, 1.25, 0.70)
        cum, false_cum, years, n = metrics(df, dep, rets)
        dd = max_dd(df, dep, rets)
        print(
            f"  {name:8s}: cum={cum:+7.2f}% false={false_cum:+7.2f}% "
            f"dd={dd:.1f}% n={n} years={years}",
            flush=True,
        )
        if name == "base":
            base_rets = rets.copy()
        scan_mod.MAKER_FEE = 0.0001
        scan_mod.TAKER_FEE = 0.0004

    print("\n=== ETH candidate leverage ===", flush=True)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    for lev in (0.5, 1.0, 1.5, 2.0):
        rets = base_rets.copy()
        rets[dep & m] = base_rets[dep & m] * lev
        cum, false_cum, years, n = metrics(df, dep, rets)
        dd = max_dd(df, dep, rets)
        print(
            f"  lev={lev:.1f}x: cum={cum:+7.2f}% dd={dd:.1f}% years={years}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
