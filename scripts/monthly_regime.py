"""Monthly trend/range classification for BTC/ETH/SOL perp 1m data.

Rule (monthly calendar, UTC):
  强趋势  |monthly ret| >= 12%  and ER >= 0.25
  趋势    |monthly ret| >= 8%  or (|ret| >= 5% and (ER >= 0.20 or ADX14 >= 25))
  区间    otherwise

ER  = |sum(logret)| / sum(|logret|)  (efficiency ratio, intra-month path)
ADX = monthly mean of daily ADX14 (causal)

Usage:
  python scripts/monthly_regime.py
"""

from __future__ import annotations

import os
import sqlite3

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data", "market.db")
SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def load_daily(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn,
        params=(symbol,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    d = df.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    return d


def monthly_regime(d: pd.DataFrame) -> pd.DataFrame:
    c = d["close"]
    lr = np.log(c / c.shift(1))
    d["logret"] = lr
    d["abslr"] = lr.abs()
    up = d["high"].diff()
    dn = -d["low"].diff()
    plus_dm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    minus_dm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    tr = pd.Series(
        np.maximum(
            d["high"] - d["low"],
            np.maximum((d["high"] - c.shift(1)).abs(), (d["low"] - c.shift(1)).abs()),
        ),
        index=d.index,
    )
    atr = wilder(tr, 14)
    pdi = 100 * wilder(plus_dm, 14) / atr
    mdi = 100 * wilder(minus_dm, 14) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    d["adx14"] = wilder(dx, 14)

    rows = []
    for m, g in d.groupby(d.index.to_period("M")):
        idx0 = g.index[0]
        pos0 = d.index.get_loc(idx0)
        prev_close = float(d["close"].iloc[pos0 - 1]) if pos0 > 0 else float(g["open"].iloc[0])
        ret = (float(g["close"].iloc[-1]) / prev_close - 1) * 100
        er = float(abs(g["logret"].sum()) / g["abslr"].sum()) if g["abslr"].sum() > 0 else 0.0
        adx = float(g["adx14"].mean())
        rows.append({"month": str(m), "ret_pct": round(ret, 2), "er": round(er, 3), "adx": round(adx, 1)})
    df = pd.DataFrame(rows)

    def cls(r):
        if abs(r["ret_pct"]) >= 12 and r["er"] >= 0.25:
            return "强趋势" + ("多" if r["ret_pct"] > 0 else "空")
        if abs(r["ret_pct"]) >= 8 or (abs(r["ret_pct"]) >= 5 and (r["er"] >= 0.20 or r["adx"] >= 25)):
            return "趋势" + ("多" if r["ret_pct"] > 0 else "空")
        return "区间"

    df["type"] = df.apply(cls, axis=1)
    return df


def main() -> None:
    results = {}
    for sym in SYMBOLS:
        df = monthly_regime(load_daily(sym))
        results[sym] = df
        df.to_csv(os.path.join(ROOT, "output", f"monthly_regime_{sym.lower()}.csv"), index=False)

    # ---- BTC full table ----
    btc = results["BTCUSDT"]
    print(f"{'月份':<8}{'涨跌%':>8}{'ER':>7}{'ADX':>6}  分类")
    for _, r in btc.iterrows():
        print(f"{r['month']:<8}{r['ret_pct']:>8.2f}{r['er']:>7.3f}{r['adx']:>6.1f}  {r['type']}")

    # ---- per-year summary ----
    print("\n=== 年度汇总（BTC） ===")
    for year, g in btc.groupby(btc["month"].str[:4]):
        tr = (g["type"] != "区间").sum()
        print(f"{year}: 区间 {len(g)-tr} 个月 / 趋势 {tr} 个月")

    # ---- 3-coin agreement matrix ----
    print("\n=== 三币分类对照（T=趋势/区间按月） ===")
    all_m = results["BTCUSDT"]["month"]
    print(f"{'月份':<8}{'BTC':<8}{'ETH':<8}{'SOL':<8}")
    for m in all_m:
        cells = []
        for sym in SYMBOLS:
            row = results[sym][results[sym]["month"] == m]
            t = row["type"].iloc[0] if len(row) else "?"
            cells.append("区间" if t == "区间" else t.replace("强趋势", "强").replace("趋势", "趋"))
        print(f"{m:<8}{cells[0]:<8}{cells[1]:<8}{cells[2]:<8}")

    print("\nsaved -> output/monthly_regime_*.csv")


if __name__ == "__main__":
    main()
