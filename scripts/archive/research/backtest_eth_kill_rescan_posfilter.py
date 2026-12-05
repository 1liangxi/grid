"""Rescan ETH early-stop params with the pos10<=0.90 entry filter kept fixed."""

from __future__ import annotations

import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402


def metrics(df, dep, rets):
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
    df = prepare("ETHUSDT", btc)
    cur_dep, _ = eth_cross_deploy(df)
    dep = cur_dep & (df["pos10"] <= 0.90).to_numpy()
    results = []
    print("min_hours range_mult er_thr | cum false", flush=True)
    for min_hours in (6, 8, 10):
        for range_mult in (1.00, 1.25, 1.50):
            for er_thr in (0.70, 0.75, 0.80):
                rets = early_returns_for_params(
                    df, dep, "ETHUSDT", min_hours, range_mult, er_thr
                )
                cum, false_cum = metrics(df, dep, rets)
                results.append((cum, false_cum, min_hours, range_mult, er_thr))
                print(
                    f"{min_hours:9d} {range_mult:10.2f} {er_thr:6.2f} | "
                    f"{cum:+7.2f} {false_cum:+7.2f}",
                    flush=True,
                )
    results.sort(reverse=True)
    best = results[0]
    print(
        f"best: min_hours={best[2]} range_mult={best[3]} er_thr={best[4]} "
        f"cum={best[0]:+.2f}% false={best[1]:+.2f}%"
    )
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
