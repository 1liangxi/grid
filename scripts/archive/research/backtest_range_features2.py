"""Second batch of range-semantic features: Hurst, vol squeeze, multi-scale
consistency, boundary bounce ratio, volume linkage."""

from __future__ import annotations

import os
import pickle
import sqlite3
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


def load_1h(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close, volume FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    h = df.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    return h


def hurst_rs(x: np.ndarray) -> float:
    """Rescaled range Hurst on a log-return series (small sample)."""
    if len(x) < 30:
        return np.nan
    # mean-corrected cumulative
    y = x - x.mean()
    z = np.cumsum(y)
    r = z.max() - z.min()
    s = x.std()
    if s == 0 or np.isnan(s):
        return np.nan
    return float(r / s)


def extra_features(df: pd.DataFrame, h: pd.DataFrame) -> pd.DataFrame:
    c = h["close"]
    lr = np.log(c / c.shift(1))
    tr = np.maximum(h["high"] - h["low"],
                    np.maximum((h["high"] - c.shift(1)).abs(), (h["low"] - c.shift(1)).abs()))
    atr6 = tr.rolling(6).mean() / c
    atr72 = tr.rolling(72).mean() / c
    vol_ratio = atr6 / atr72.replace(0, np.nan)          # vol squeeze
    atr_slope = atr72.diff(24)                            # vol trend
    # multi-scale direction consistency
    lr4 = np.log(c / c.shift(4))
    lr24 = np.log(c / c.shift(24))
    sgn4 = np.sign(lr4)
    sgn24 = np.sign(lr24)
    agree = (sgn4 == sgn24).astype(float)
    agree72 = agree.rolling(72).mean()                   # directional agreement
    # volume linkage: volume per unit move
    vol_per_move = h["volume"] / (h["high"] - h["low"]).replace(0, np.nan)
    vol_med = h["volume"].rolling(72).median()
    vol_ratio2 = h["volume"] / vol_med.replace(0, np.nan)  # volume vs recent
    # Hurst on hourly log returns (72h window)
    hurst_vals = lr.rolling(72).apply(lambda w: hurst_rs(w.to_numpy()), raw=False)

    out = []
    for s in df["start"]:
        t = s.tz_convert("UTC") - timedelta(hours=1)
        out.append((
            float(vol_ratio.asof(t)), float(atr_slope.asof(t)),
            float(agree72.asof(t)), float(vol_per_move.asof(t)),
            float(vol_ratio2.asof(t)), float(hurst_vals.asof(t)),
        ))
    return pd.DataFrame(out, columns=["vol_ratio", "atr_slope", "agree72",
                                      "vol_per_move", "vol_ratio2", "hurst"])


def main() -> None:
    t0 = time.time()
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        h = load_1h(sym)
        ef = extra_features(df, h)
        df = pd.concat([df, ef], axis=1)
        blind = df[df["year"].isin((2023, 2024, 2025, 2026))]
        calm = blind["calm"] == 1
        trend = blind["calm"] == 0
        print(f"\n=== {sym}: feature batch-2 discrimination (blind) ===")
        for c in ("vol_ratio", "atr_slope", "agree72", "vol_per_move", "vol_ratio2", "hurst"):
            mc, mt = blind.loc[calm, c].mean(), blind.loc[trend, c].mean()
            sc, st = blind.loc[calm, c].std(), blind.loc[trend, c].std()
            eff = (mc - mt) / max((sc + st) / 2, 1e-9)
            print(f"  {c:12s}: calm={mc:+.4f} trend={mt:+.4f} eff={eff:+.2f}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
