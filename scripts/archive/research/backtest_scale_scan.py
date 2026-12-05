"""Which time scale is calm most predictable on each coin?

For lookahead windows N in {1,2,3,5,7,10,14} days: past-calm (trailing N-day
ER<0.30 & amplitude in coin-adaptive 30-70pct) -> future-calm conversion rate
vs base rate.  High lift = that scale is causally tractable (like BTC weekly).
No grid simulation; pure signal-strength scan.

Usage:
  python scripts/backtest_scale_scan.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_1h(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    h = df.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return h


def scale_features(h: pd.DataFrame, n_hours: int) -> pd.DataFrame:
    c = h["close"]
    lr = np.log(c / c.shift(1))
    er = lr.rolling(n_hours).sum().abs() / lr.abs().rolling(n_hours).sum()
    rng = (h["high"].rolling(n_hours).max() - h["low"].rolling(n_hours).min()) / c
    d = pd.DataFrame({"er": er, "rng": rng}).resample("1D").last()
    return d


def main() -> None:
    t0 = time.time()
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        h = load_1h(sym)
        print(f"\n=== {sym} ===")
        for ndays in range(1, 11):
            nh = ndays * 24
            d = scale_features(h, nh).dropna()
            # adaptive amplitude band per scale (30-70 pct, rolling 240d)
            lo = d["rng"].rolling(240, min_periods=120).quantile(0.30)
            hi = d["rng"].rolling(240, min_periods=120).quantile(0.70)
            past = (d["er"] < 0.30) & (d["rng"] >= lo) & (d["rng"] <= hi)
            # future calm = shift(-ndays) of the same definition
            fut = past.shift(-ndays)
            valid = past & fut.notna()
            if valid.sum() < 20:
                continue
            conv = float(fut[valid].mean() * 100)
            base = float(fut.notna()[past.notna()].mean() * 100) if past.notna().sum() else 0.0
            # simpler base: overall future-calm rate
            base = float(fut.dropna().mean() * 100)
            print(f"  N={ndays:2d}d: P(future calm | past calm)={conv:5.1f}%  "
                  f"base={base:5.1f}%  lift={conv-base:+5.1f}pp")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
