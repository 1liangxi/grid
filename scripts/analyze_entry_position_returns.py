"""Does entry price position predict current-entry session returns?"""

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


def main() -> None:
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)
        m = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep
        sub = df[m].copy()
        sub["pos_bucket"] = pd.qcut(sub["pos10"], 4, labels=["Q1_low", "Q2", "Q3", "Q4_high"], duplicates="drop")
        print(f"\n=== {sym}: current-entry return by pos10 bucket ===")
        for bucket, g in sub.groupby("pos_bucket", observed=True):
            r = g["ret"].to_numpy()
            cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            calm = float(g["calm"].mean() * 100)
            win = float((r > 0).mean() * 100)
            print(
                f"  {bucket:8s}: n={len(g):3d} cum={cum:+8.2f}% "
                f"win={win:3.0f}% calm={calm:3.0f}%"
            )


if __name__ == "__main__":
    main()
