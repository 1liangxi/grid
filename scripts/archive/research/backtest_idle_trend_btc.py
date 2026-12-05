"""BTC trend leg only during three-coin grid idle periods."""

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


def in_any_interval(ts, intervals):
    ms = int(ts.timestamp() * 1000)
    return any(s <= ms <= e for s, e in intervals)


def main() -> None:
    t0 = time.time()
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    daily = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='BTCUSDT' AND timeframe='1d' ORDER BY ts_utc",
        conn,
    )
    conn.close()
    daily["ts_utc"] = pd.to_datetime(daily["ts_utc"], unit="ms", utc=True)
    daily = daily.set_index("ts_utc").sort_index()

    all_intervals = btc_intervals() + sol_intervals() + eth_intervals()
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
    idle = []
    active = []
    for t in trades:
        if in_any_interval(t["entry_day"], all_intervals):
            active.append(t)
        else:
            idle.append(t)

    def summarize(name, sel):
        if not sel:
            print(f"{name}: no trades")
            return
        rets = [x["ret"] for x in sel]
        cum = float((1 + pd.Series(rets)).prod() - 1) * 100
        wins = float((pd.Series(rets) > 0).mean() * 100)
        pnl = sum(x["pnl"] for x in sel)
        print(
            f"{name}: n={len(sel)} cum={cum:+.2f}% win={wins:.0f}% pnl={pnl:+.0f}"
        )

    print("=== BTC trend leg vs grid idle periods ===", flush=True)
    summarize("all trades", trades)
    summarize("idle-entry trades", idle)
    summarize("active-entry trades", active)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
