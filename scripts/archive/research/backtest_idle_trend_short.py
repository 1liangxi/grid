"""Shorter-exit idle trend leg scan."""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from estimate_active_time import btc_intervals, eth_intervals, sol_intervals, union_seconds  # noqa: E402
from trend_breakout_scan import run_breakout  # noqa: E402


def in_intervals(ts, intervals):
    ms = int(ts.timestamp() * 1000)
    return any(s <= ms <= e for s, e in intervals)


def load_daily(symbol):
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1d' ORDER BY ts_utc",
        conn,
        params=(symbol,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    return df.set_index("ts_utc").sort_index()


def main() -> None:
    t0 = time.time()
    all_intervals = btc_intervals() + sol_intervals() + eth_intervals()
    configs = [(40, 20), (40, 10), (20, 10), (20, 5), (60, 20)]
    for n, x in configs:
        idle_trades = []
        trade_intervals = []
        for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
            daily = load_daily(sym)
            trades = run_breakout(
                daily,
                n,
                x,
                risk_pct=0.01,
                stop_atr=2.0,
                long_only=False,
                ma_filter=True,
                ma_len=200,
                start_ts=pd.Timestamp("2023-01-01", tz="UTC"),
            )
            idle = [t for t in trades if not in_intervals(t["entry_day"], all_intervals)]
            idle_trades.extend(idle)
            trade_intervals.extend(
                [
                    (
                        int(t["entry_day"].timestamp() * 1000),
                        int(t["exit_day"].timestamp() * 1000),
                    )
                    for t in idle
                ]
            )
        rets = [t["ret"] for t in idle_trades]
        cum = float((1 + pd.Series(rets)).prod() - 1) * 100 if rets else 0.0
        if idle_trades:
            tr = pd.DataFrame(idle_trades).sort_values("exit_day")
            eq = (1 + tr["ret"]).cumprod()
            peak = np.maximum.accumulate(eq)
            maxdd = float(np.max((peak - eq) / peak) * 100)
        else:
            maxdd = 0.0
        hours = sum(t["hours"] for t in idle_trades)
        avg_h = hours / len(idle_trades) if idle_trades else 0.0
        union_h = union_seconds(trade_intervals) / 3_600_000
        long_n = sum(1 for t in idle_trades if t["side"] == 1)
        short_n = sum(1 for t in idle_trades if t["side"] == -1)
        print(
            f"D{n}/D{x}: trades={len(idle_trades):2d} cum={cum:+7.2f}% "
            f"dd={maxdd:4.2f}% avg_hold={avg_h/24:4.1f}d union={union_h/24:5.1f}d "
            f"long={long_n} short={short_n}",
            flush=True,
        )
        combined_union = union_seconds(all_intervals + trade_intervals) / 3_600_000
        window_h = (
            int(pd.Timestamp("2026-08-15", tz="UTC").timestamp() * 1000)
            - int(pd.Timestamp("2023-01-01", tz="UTC").timestamp() * 1000)
        ) / 3_600_000
        print(f"      combined grid+trend coverage={combined_union/window_h*100:.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
