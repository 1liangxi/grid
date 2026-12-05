"""Reverse angle: avoid TREND (easy to detect) instead of identifying ranges.

SOL/ETH are trend-heavy; trend should be more detectable than calm.  Strategy:
default deploy the grid; skip/exit sessions where recent 24h ER is high.
First validate trend persistence: does high recent-24h ER predict continued
trend (negative grid returns)?

Usage:
  python scripts/backtest_trend_avoid.py
"""

from __future__ import annotations

import os
import pickle
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    t0 = time.time()
    for sym in ("ETHUSDT", "SOLUSDT", "BTCUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        # session-level trend proxy: prior session ER (causal)
        prior_er = df["sess_er"].shift(1)
        prior_rng = df["sess_rng"].shift(1)
        blind = df["year"].isin((2023, 2024, 2025, 2026))
        print(f"\n=== {sym}: prior-session ER as trend predictor ===")
        # grid return by prior ER buckets
        for lo, hi in ((0.0, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 1.01)):
            m = blind & prior_er.between(lo, hi)
            if m.sum() < 10:
                continue
            r = df.loc[m, "ret"]
            cum = float((1 + r).prod() - 1) * 100
            calm_rate = float(df.loc[m, "calm"].mean() * 100)
            print(f"  priorER[{lo:.1f},{hi:.1f}): n={int(m.sum()):4d} "
                  f"avg={r.mean()*100:+.3f}% cum={cum:+7.2f}% calm_rate={calm_rate:.0f}%")
        # avoid-trend strategy: deploy only when prior ER < thr
        for thr in (0.3, 0.5, 0.7):
            m = blind & (prior_er < thr)
            r = df.loc[m, "ret"]
            cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            by = {}
            for ty in (2023, 2024, 2025, 2026):
                mm = (df["year"] == ty) & (prior_er < thr)
                rr = df.loc[mm, "ret"]
                by[ty] = round(float((1 + rr).prod() - 1) * 100, 2) if len(rr) else 0.0
            print(f"  avoid-trend (priorER<{thr}): cum={cum:+7.2f}% n={int(m.sum()):4d} "
                  f"years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
