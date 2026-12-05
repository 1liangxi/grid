"""ETH entry position filter on top of current entry + fixed kill."""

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
    return cum, false_cum, int((dep & m).sum())


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    sym = "ETHUSDT"
    df = prepare(sym, btc)
    cur_dep, _ = eth_cross_deploy(df)
    print("pos_max  cum  false  n")
    for pos_max in (0.60, 0.65, 0.70, 0.75, 0.80, 0.90, 1.00):
        dep = cur_dep & (df["pos10"] <= pos_max).to_numpy()
        rets = early_returns_for_params(df, dep, sym, 8, 1.25, 0.75)
        cum, false_cum, n = metrics(df, dep, rets)
        print(f"{pos_max:.2f}  {cum:+7.2f}  {false_cum:+7.2f}  {n:3d}")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
