"""Idle-period trend leg across BTC/ETH/SOL."""

from __future__ import annotations

import os
import sqlite3
import sys
import time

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
    total_idle_hours = 0.0
    total_trade_hours = 0.0
    all_idle_trades = []
    trade_intervals = []
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        daily = load_daily(sym)
        trades = run_breakout(
            daily,
            40,
            20,
            risk_pct=0.01,
            stop_atr=2.0,
            long_only=False,
            ma_filter=True,
            ma_len=200,
            start_ts=pd.Timestamp("2023-01-01", tz="UTC"),
        )
        idle = [t for t in trades if not in_intervals(t["entry_day"], all_intervals)]
        rets = [t["ret"] for t in idle]
        cum = float((1 + pd.Series(rets)).prod() - 1) * 100 if rets else 0.0
        pnl = sum(t["pnl"] for t in idle)
        hours = sum(t["hours"] for t in idle)
        print(
            f"{sym}: idle trades={len(idle)} cum={cum:+.2f}% pnl={pnl:+.0f} hours={hours:.0f} "
            f"long={sum(1 for t in idle if t['side']==1)} short={sum(1 for t in idle if t['side']==-1)}",
            flush=True,
        )
        all_idle_trades.extend(idle)
        total_trade_hours += hours
        trade_intervals.extend(
            [
                (
                    int(t["entry_day"].timestamp() * 1000),
                    int(t["exit_day"].timestamp() * 1000),
                )
                for t in idle
            ]
        )
    rets = [t["ret"] for t in all_idle_trades]
    cum = float((1 + pd.Series(rets)).prod() - 1) * 100 if rets else 0.0
    pnl = sum(t["pnl"] for t in all_idle_trades)
    print(
        f"\nTOTAL idle-entry trend leg: trades={len(all_idle_trades)} "
        f"cum={cum:+.2f}% pnl={pnl:+.0f} hours={total_trade_hours:.0f}",
        flush=True,
    )
    start_ms = int(pd.Timestamp("2023-01-01", tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp("2026-08-15", tz="UTC").timestamp() * 1000)
    window_h = (end_ms - start_ms) / 3_600_000
    idle_trend_union_h = union_seconds(trade_intervals) / 3_600_000
    combined = all_intervals + trade_intervals
    combined_union_h = union_seconds(combined) / 3_600_000
    print(
        f"idle-trend union hours={idle_trend_union_h:.0f} "
        f"({idle_trend_union_h/window_h*100:.1f}% of window)",
        flush=True,
    )
    print(
        f"combined grid+idle-trend union={combined_union_h/window_h*100:.1f}% of window",
        flush=True,
    )
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
