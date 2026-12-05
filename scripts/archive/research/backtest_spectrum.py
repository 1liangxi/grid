"""Market-state spectrum: ER-quantile x amplitude-quantile (per-coin adaptive).

Price moves on a universal spectrum (strong-trend -> narrow-range ->
wide-range -> range).  State is defined RELATIVE to each coin's own history
(rolling quantiles), so recognition is universal (zero absolute thresholds).
Test: does a 'range state' (low ER-quantile & mid amplitude-quantile) map to
profitable sessions on BTC/ETH/SOL/TRX?

Usage:
  python scripts/backtest_spectrum.py
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "TRXUSDT")
    for sym in symbols:
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        # per-coin rolling quantiles (causal, shift 1)
        w = 52
        er_q = df["sess_er"].rolling(w, min_periods=20).rank(pct=True).shift(1)
        rng_q = df["sess_rng"].rolling(w, min_periods=20).rank(pct=True).shift(1)
        # range state: low ER-quantile & mid amplitude-quantile
        range_state = (er_q < 0.35) & (rng_q >= 0.25) & (rng_q <= 0.70)
        blind = df["year"].isin((2023, 2024, 2025, 2026))
        m = blind & range_state
        r = df.loc[m, "ret"]
        cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        all_m = blind & range_state.notna()
        all_r = df.loc[all_m, "ret"]
        all_cum = float((1 + all_r).prod() - 1) * 100 if len(all_r) else 0.0
        print(f"\n=== {sym} spectrum range-state ===")
        print(f"  range-state sessions: {int(m.sum())} ({m.sum()/max(all_m.sum(),1)*100:.0f}% of valid) "
              f"avg={r.mean()*100:+.3f}% win={(r>0).mean()*100:.0f}% "
              f"blind_cum={cum:+7.2f}%")
        print(f"  all-sessions blind_cum={all_cum:+7.2f}%")
        # per-year
        by = {}
        for ty in (2023, 2024, 2025, 2026):
            mm = (df["year"] == ty) & range_state
            rr = df.loc[mm, "ret"]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2) if len(rr) else 0.0
        print(f"  per-year: {by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
