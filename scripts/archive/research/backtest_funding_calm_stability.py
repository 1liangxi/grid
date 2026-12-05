"""Check calm-session stability across years/regimes for BTC/ETH/SOL:
does a calm label mean the same thing in different eras?"""

from __future__ import annotations

import os
import pickle
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import (  # noqa: E402
    add_funding_features, load_funding_series,
)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym)
        print(f"\n=== {sym} ===")
        # calm ratio and calm returns by year
        for y in sorted(df["year"].unique()):
            sub = df[df["year"] == y]
            calm = sub[sub["calm"] == 1]
            print(f"  {y}: n={len(sub):3d} calm={len(calm):3d} ({len(calm)/len(sub)*100:.0f}%) "
                  f"calm_avg={calm['ret'].mean()*100:+.3f}% "
                  f"trend_avg={sub[sub['calm']==0]['ret'].mean()*100:+.3f}% "
                  f"all_avg={sub['ret'].mean()*100:+.3f}%")
        # calm feature stability: fnd7_mean / rng72 / er5 means by year
        print("  feature means (calm sessions by year):")
        for y in sorted(df["year"].unique()):
            calm = df[(df["year"] == y) & (df["calm"] == 1)]
            if len(calm) < 5:
                continue
            print(f"    {y}: rng72={calm['rng72'].mean():.3f} er5={calm['er5'].mean():.3f} "
                  f"fnd7={calm['fnd7_mean'].mean():+.5f} fnd7_std={calm['fnd7_std'].mean():.5f}")


if __name__ == "__main__":
    main()
