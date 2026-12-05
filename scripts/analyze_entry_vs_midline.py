"""Diagnostic: current-entry returns by price position vs trailing 72h midline."""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_new_features_auc import load_1h  # noqa: E402


def main() -> None:
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)
        h = load_1h(sym)
        rows = []
        for i in df.index[dep & np.isin(df["year"].to_numpy(), TEST_YEARS)]:
            r = df.loc[i]
            cutoff = r["start"].tz_convert("UTC") - pd.Timedelta(hours=1)
            win = h[h.index <= cutoff].tail(72)
            if len(win) < 24:
                continue
            hh = win["high"].max()
            ll = win["low"].min()
            mid = (hh + ll) / 2
            pos = (win["close"].iloc[-1] - mid) / (hh - ll) if hh > ll else 0.0
            rows.append({"ret": r["ret"], "calm": r["calm"], "pos_mid": pos})
        sub = pd.DataFrame(rows)
        sub["bucket"] = pd.qcut(sub["pos_mid"], 4, labels=["low", "mid_low", "mid_high", "high"], duplicates="drop")
        print(f"\n=== {sym}: current-entry return by midline position ===")
        for bucket, g in sub.groupby("bucket", observed=True):
            r = g["ret"].to_numpy()
            cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            calm = float(g["calm"].mean() * 100)
            win = float((r > 0).mean() * 100)
            print(f"  {bucket:8s}: n={len(g):3d} cum={cum:+8.2f}% win={win:3.0f}% calm={calm:3.0f}%")


if __name__ == "__main__":
    main()
