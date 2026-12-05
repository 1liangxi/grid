"""Volume features for calm discrimination: level, trend, OBV slope,
directional volume, divergence."""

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


def volume_features(df: pd.DataFrame, h: pd.DataFrame) -> pd.DataFrame:
    v = h["volume"]
    c = h["close"]
    # OBV: cumulative +vol on up bars, -vol on down bars
    direction = np.sign(c.diff())
    obv = (direction * v).cumsum()
    obv_slope24 = obv.diff(24) / v.rolling(24).mean().replace(0, np.nan)  # 24h OBV drift
    # volume trend: 7d avg vs 30d avg
    v7 = v.rolling(168).mean()
    v30 = v.rolling(720).mean()
    v_trend = v7 / v30.replace(0, np.nan)
    # directional volume: up-day volume / down-day volume (7d)
    up_v = (direction > 0) * v
    dn_v = (direction < 0) * v
    up_ratio = up_v.rolling(168).sum() / dn_v.rolling(168).sum().replace(0, np.nan)
    # volume concentration: share of volume in top-10% bars (7d)
    v_conc = v.rolling(168).apply(
        lambda w: w.nlargest(17).sum() / w.sum() if w.sum() > 0 else np.nan, raw=False)
    # volume-return divergence: |ret| small but volume high (7d)
    ret_abs = np.log(c / c.shift(1)).abs()
    v_ret = (ret_abs * 0 + v)  # placeholder
    div = (v / v.rolling(168).median().replace(0, np.nan)) / \
          (ret_abs.rolling(168).mean().replace(0, np.nan) + 1e-9)

    out = []
    for s in df["start"]:
        t = s.tz_convert("UTC") - timedelta(hours=1)
        out.append((
            float(v.asof(t)), float(v_trend.asof(t)), float(obv_slope24.asof(t)),
            float(up_ratio.asof(t)), float(v_conc.asof(t)), float(div.asof(t)),
        ))
    return pd.DataFrame(out, columns=["vol_level", "v_trend", "obv_slope24",
                                      "up_ratio", "v_conc", "v_div"])


def main() -> None:
    t0 = time.time()
    for sym in ("ETHUSDT", "SOLUSDT", "BTCUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        h = load_1h(sym)
        vf = volume_features(df, h)
        df = pd.concat([df, vf], axis=1)
        blind = df[df["year"].isin((2023, 2024, 2025, 2026))]
        calm = blind["calm"] == 1
        trend = blind["calm"] == 0
        print(f"\n=== {sym}: volume-feature discrimination (blind) ===")
        for c in ("vol_level", "v_trend", "obv_slope24", "up_ratio", "v_conc", "v_div"):
            mc, mt = blind.loc[calm, c].mean(), blind.loc[trend, c].mean()
            sc, st = blind.loc[calm, c].std(), blind.loc[trend, c].std()
            eff = (mc - mt) / max((sc + st) / 2, 1e-9)
            print(f"  {c:12s}: calm={mc:+.3f} trend={mt:+.3f} eff={eff:+.2f}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
