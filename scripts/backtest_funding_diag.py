"""Diagnose funding-feature discriminative power: calm vs trend sessions."""

from __future__ import annotations

import os
import pickle
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES, add_funding_features, load_funding_series,
)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym)
        calm = df[df["calm"] == 1]
        trend = df[df["calm"] == 0]
        print(f"\n=== {sym} (calm n={len(calm)}, trend n={len(trend)}) ===")
        for c in FUND_FEATURES:
            mc, mt = calm[c].mean(), trend[c].mean()
            sc, st = calm[c].std(), trend[c].std()
            diff = (mc - mt) / max(sc, 1e-9)
            print(f"  {c:12s} calm={mc:+.5f} trend={mt:+.5f} "
                  f"std_c={sc:.5f} std_t={st:.5f} eff={diff:+.2f}")
        # returns by funding quartile
        if "fnd7_mean" in df:
            q = pd.qcut(df["fnd7_mean"], 4, labels=False, duplicates="drop")
            print("  fnd7_mean quartile -> avg session ret:")
            for qi in sorted(q.dropna().unique()):
                m = q == qi
                print(f"    q{int(qi)+1}: n={int(m.sum())} avg={df.loc[m,'ret'].mean()*100:+.3f}%")


if __name__ == "__main__":
    main()
