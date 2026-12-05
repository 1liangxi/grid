"""Step 1: how much time is each coin in a range? (daily, 7d window)

Range state (causal-free, used for EX-POST statistics):
  day t is "range" if trailing 7d ER < 0.30 AND trailing 7d high-low range is
  in [2%, 8%].  ER = |net move| / total path over trailing 168h.
  (7d range = (max high - min low) over 168h / close -- weekly amplitude.)

Reports: share of range days (all sample + by year), # segments, avg length.

Usage:
  python scripts/range_time_stats.py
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


def range_days(h: pd.DataFrame) -> pd.DataFrame:
    c = h["close"]
    lr = np.log(c / c.shift(1))
    er7 = lr.rolling(168).sum().abs() / lr.abs().rolling(168).sum()
    rng7 = (h["high"].rolling(168).max() - h["low"].rolling(168).min()) / c
    d = pd.DataFrame({"close": c, "er7": er7, "rng7": rng7}).resample("1D").last()
    d["is_range"] = (d["er7"] < 0.30) & (d["rng7"] >= 0.02) & (d["rng7"] <= 0.08)
    d["year"] = d.index.tz_convert("Asia/Shanghai").year
    return d


def segments(mask: np.ndarray) -> list[int]:
    segs, cur = [], 0
    for v in mask:
        if v:
            cur += 1
        else:
            if cur:
                segs.append(cur)
            cur = 0
    if cur:
        segs.append(cur)
    return segs


def main() -> None:
    t0 = time.time()
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        h = load_1h(sym)
        d = range_days(h)
        d = d.dropna(subset=["er7"])
        total = len(d)
        n_range = int(d["is_range"].sum())
        print(f"\n=== {sym} (daily, 7d ER<0.30 & 7d range 2-8%) ===")
        print(f"  total days: {total}  range days: {n_range} ({n_range/total*100:.1f}%)")
        for y in sorted(d["year"].unique()):
            sub = d[d["year"] == y]
            nr = int(sub["is_range"].sum())
            if len(sub) > 100:
                print(f"    {y}: {nr}/{len(sub)} = {nr/len(sub)*100:5.1f}%")
        segs = segments(d["is_range"].to_numpy())
        if segs:
            print(f"  segments: {len(segs)}  avg len: {np.mean(segs):.1f}d  "
                  f"max: {max(segs)}d  median: {np.median(segs):.0f}d")
        # sensitivity: ER threshold
        for ethr in (0.25, 0.35, 0.40):
            m = (d["er7"] < ethr) & (d["rng7"] >= 0.02) & (d["rng7"] <= 0.08)
            print(f"    [ER<{ethr}] range share: {m.mean()*100:.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
