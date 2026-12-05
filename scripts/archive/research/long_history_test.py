"""Long-history validation (2019-2026): 200MA-filtered breakout trend legs."""

from __future__ import annotations

import os
import sqlite3
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from trend_breakout_scan import run_breakout, agg  # noqa: E402

START_MS = 1546300800000


def load_bars(symbol: str, tf: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe=? AND ts_utc >= ? ORDER BY ts_utc",
        conn, params=(symbol, tf, START_MS),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    return df.set_index("ts_utc").sort_index()


def yearly(trades: list[dict]) -> dict:
    out = {}
    for t in trades:
        y = t["exit_day"].year
        out.setdefault(y, []).append(t["ret"])
    rows = {}
    for y, rets in sorted(out.items()):
        rows[y] = float(np.prod(1 + np.array(rets)) - 1)
    return rows


def main() -> None:
    for symbol in ("BTCUSDT", "ETHUSDT"):
        daily = load_bars(symbol, "1d")
        h4 = load_bars(symbol, "4h")
        cfgs = [
            ("日线 D40+200MA 1%", daily, 40, 20, 0.01),
            ("日线 D40+200MA 2%", daily, 40, 20, 0.02),
            ("4h D60+200MA 1%", h4, 60, 30, 0.01),
            ("4h D60+200MA 2%", h4, 60, 30, 0.02),
        ]
        print(f"\n=== {symbol} 2019-2026 长周期（200MA 过滤突破）===")
        for label, bars, n, x, risk in cfgs:
            trades = run_breakout(bars, n, x, risk_pct=risk, ma_filter=True, ma_len=200)
            years = yearly(trades)
            total = float(np.prod([1 + t["ret"] for t in trades]) - 1)
            years_str = " ".join(f"{y}:{v*100:+.1f}%" for y, v in years.items())
            a_all = agg(trades, None)
            print(f"{label:<20} trades={len(trades):>3} | 总收益 {total*100:+.1f}% | DD {a_all['dd']*100:.1f}%")
            print(f"    {years_str}")


if __name__ == "__main__":
    main()
