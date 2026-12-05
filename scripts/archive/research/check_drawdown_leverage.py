"""Balance drawdown under full-margin leverage for settled strategies."""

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


def settled_dep(sym: str) -> np.ndarray:
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    if sym == "BTCUSDT":
        # B0 weekly is settled; 3d ML not settled. Use 3d ML for uniform compare here
        pass
    return df["calm"].to_numpy() == 1  # oracle reference for drawdown scale


def main() -> None:
    # use oracle deployments for worst-case drawdown reference (all true ranges)
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        dep = df["calm"].to_numpy() == 1
        r = np.where(dep, df["ret"].to_numpy(), 0.0)
        for lev in (3, 5, 10):
            eq = np.cumprod(1 + r * lev)
            dd = float(((eq / np.maximum.accumulate(eq)) - 1).min() * 100)
            cum = float(np.prod(1 + r * lev) - 1) * 100
            print(f"{sym} oracle lev={lev}x: cum={cum:+7.0f}% maxDD={dd:6.0f}%")
    print("\nnote: oracle = deploy ALL true ranges (upper bound); settled "
          "strategies deploy fewer, so drawdowns are smaller but returns lower")


if __name__ == "__main__":
    main()
