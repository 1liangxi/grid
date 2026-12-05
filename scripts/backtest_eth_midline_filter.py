"""ETH midline-position entry filter vs pos10 filter."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_new_features_auc import load_1h  # noqa: E402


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
    h = load_1h(sym)
    pos_mid = np.full(len(df), np.nan)
    for i, r in df.iterrows():
        cutoff = r["start"].tz_convert("UTC") - pd.Timedelta(hours=1)
        win = h[h.index <= cutoff].tail(72)
        if len(win) < 24:
            continue
        hh = win["high"].max()
        ll = win["low"].min()
        mid = (hh + ll) / 2
        pos_mid[i] = (win["close"].iloc[-1] - mid) / (hh - ll) if hh > ll else 0.0
    df["pos_mid"] = pos_mid
    cur_dep, _ = eth_cross_deploy(df)
    print("pos_mid_max  cum  false  n")
    for thr in (-0.1, 0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0):
        dep = cur_dep & (df["pos_mid"] <= thr).to_numpy()
        rets = early_returns_for_params(df, dep, sym, 8, 1.25, 0.75)
        cum, false_cum, n = metrics(df, dep, rets)
        print(f"{thr:.2f}  {cum:+7.2f}  {false_cum:+7.2f}  {n:3d}")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
