"""Universal 'tradable microstructure': frequent mid-crossings + stable channel.

Grid profits when price oscillates through levels inside a stable channel.
Define this state with RELATIVE quantiles (no absolute thresholds) and test
across BTC/ETH/SOL: does it mark profitable sessions everywhere?

Usage:
  python scripts/backtest_tradable_structure.py
"""

from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_range_features import range_semantic_features, load_1h  # noqa: E402


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    t0 = time.time()
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        h = load_1h(sym)
        sem = range_semantic_features(df, h)
        df = pd.concat([df, sem], axis=1)
        # relative quantiles (rolling 52, causal)
        for c in ("n_cross", "ch_slope", "ch_width", "mean_dev"):
            df[f"{c}_q"] = df[c].rolling(52, min_periods=20).rank(pct=True).shift(1)
        # tradable state: frequent crossings + stable channel
        tradable = (df["n_cross_q"] >= 0.60) & (df["ch_slope_q"] <= 0.40)
        # alternative: crossings high + width moderate
        tradable2 = (df["n_cross_q"] >= 0.60) & (df["ch_width_q"].between(0.30, 0.70))
        blind = df["year"].isin((2023, 2024, 2025, 2026))
        print(f"\n=== {sym} tradable microstructure (universal quantile def) ===")
        for name, mask in (("cross+stable", tradable), ("cross+width", tradable2)):
            m = blind & mask
            r = df.loc[m, "ret"]
            cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            by = {}
            for ty in (2023, 2024, 2025, 2026):
                mm = (df["year"] == ty) & mask
                rr = df.loc[mm, "ret"]
                by[ty] = round(float((1 + rr).prod() - 1) * 100, 2) if len(rr) else 0.0
            print(f"  {name:13s}: n={int(m.sum()):3d} avg={r.mean()*100:+.3f}% "
                  f"win={(r>0).mean()*100:.0f}% blind={cum:+7.2f}% years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
