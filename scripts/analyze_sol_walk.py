"""SOL price-structure analysis 2020-2026: yearly/monthly regime, vol, moves."""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CN_TZ = "Asia/Shanghai"


def load_daily(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close, volume FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    d = df.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "mean"}).dropna()
    d["year"] = d.index.tz_convert(CN_TZ).year
    d["month"] = d.index.tz_convert(CN_TZ).month
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    return d


def main() -> None:
    t0 = time.time()
    d = load_daily("SOLUSDT")
    print(f"SOL daily data: {len(d)} days ({time.time()-t0:.0f}s)")

    print("\n=== yearly overview ===")
    for y in sorted(d["year"].unique()):
        sub = d[d["year"] == y]
        ret = float(sub["close"].iloc[-1] / sub["close"].iloc[0] - 1) * 100
        eq = (1 + sub["lr"]).cumprod()
        dd = float(((eq / eq.cummax()) - 1).min() * 100)
        # daily vol
        vol = float(sub["lr"].std() * np.sqrt(365) * 100)
        # 7d rolling amplitude median
        rng7 = (sub["high"].rolling(7).max() - sub["low"].rolling(7).min()) / sub["close"]
        print(f"  {y}: ret={ret:+7.1f}%  maxDD={dd:-7.1f}%  ann_vol={vol:5.1f}%  "
              f"med7d_amp={rng7.median()*100:5.1f}%  "
              f"start={sub['close'].iloc[0]:.0f} end={sub['close'].iloc[-1]:.0f}")

    print("\n=== monthly returns (%) ===")
    d["ym"] = d["year"] * 100 + d["month"]
    for ym in sorted(d["ym"].unique()):
        sub = d[d["ym"] == ym]
        ret = float(sub["close"].iloc[-1] / sub["close"].iloc[0] - 1) * 100
        bar = "█" * int(min(abs(ret), 50)) if abs(ret) > 1 else ""
        print(f"  {ym}: {ret:+7.1f}% {bar}")

    # trend/range structure per year (7d ER & amplitude)
    print("\n=== regime structure per year (7d ER / amplitude) ===")
    c = d["close"]
    lr = d["lr"]
    d["er7"] = lr.rolling(7).sum().abs() / lr.abs().rolling(7).sum()
    for y in sorted(d["year"].unique()):
        sub = d[d["year"] == y]
        er_med = sub["er7"].median()
        rng7 = (sub["high"].rolling(7).max() - sub["low"].rolling(7).min()) / sub["close"]
        # share of days with big 7d move (>15%)
        big = float((rng7 > 0.15).mean() * 100)
        print(f"  {y}: 7dER med={er_med:.2f}  med7dAmp={rng7.median()*100:5.1f}%  "
              f"days>15%amp={big:4.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
