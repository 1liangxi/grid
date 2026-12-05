"""Check actual grid capital utilisation in settled backtests (avg_inv_notional)."""

from __future__ import annotations

import os
import pickle
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        blind = df["year"].isin((2023, 2024, 2025, 2026))
        dep = blind & (df["calm"] == 1)  # oracle-like deployed set for reference
        if "avg_inv_notional" not in df.columns:
            print(f"{sym}: no avg_inv_notional in dataset (need to recheck)")
            continue
        inv = df.loc[dep, "avg_inv_notional"]
        print(f"{sym}: deployed {int(dep.sum())} sessions, "
              f"avg_inv_notional/CAP = {inv.mean()/10000*100:.0f}% "
              f"(median {inv.median()/10000*100:.0f}%)")


if __name__ == "__main__":
    main()
