"""Robustness of per-coin tradable-structure combos (parameter sensitivity)."""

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


def prep(sym: str) -> pd.DataFrame:
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    h = load_1h(sym)
    sem = range_semantic_features(df, h)
    df = pd.concat([df, sem], axis=1)
    for c in ("n_cross", "ch_slope", "ch_width", "mean_dev"):
        df[f"{c}_q"] = df[c].rolling(52, min_periods=20).rank(pct=True).shift(1)
    return df


def blind_ret(df: pd.DataFrame, mask: pd.Series) -> tuple[float, dict]:
    blind = df["year"].isin((2023, 2024, 2025, 2026))
    m = blind & mask
    r = df.loc[m, "ret"]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    by = {}
    for ty in (2023, 2024, 2025, 2026):
        mm = (df["year"] == ty) & mask
        rr = df.loc[mm, "ret"]
        by[ty] = round(float((1 + rr).prod() - 1) * 100, 2) if len(rr) else 0.0
    return cum, by


def main() -> None:
    t0 = time.time()
    # ETH: cross+stable sensitivity
    df = prep("ETHUSDT")
    print("=== ETH: n_cross_q >= a & ch_slope_q <= b ===")
    for a in (0.5, 0.6, 0.7):
        for b in (0.3, 0.4, 0.5):
            mask = (df["n_cross_q"] >= a) & (df["ch_slope_q"] <= b)
            cum, by = blind_ret(df, mask)
            print(f"  cross>={a} slope<={b}: blind={cum:+7.2f}% n={int(mask.sum())} "
                  f"years={by}")
    # SOL: cross+width sensitivity
    df = prep("SOLUSDT")
    print("\n=== SOL: n_cross_q >= a & ch_width_q in [lo, hi] ===")
    for a in (0.5, 0.6, 0.7):
        for lo, hi in ((0.2, 0.8), (0.3, 0.7), (0.4, 0.6)):
            mask = (df["n_cross_q"] >= a) & (df["ch_width_q"] >= lo) & (df["ch_width_q"] <= hi)
            cum, by = blind_ret(df, mask)
            print(f"  cross>={a} width[{lo},{hi}]: blind={cum:+7.2f}% n={int(mask.sum())} "
                  f"years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
