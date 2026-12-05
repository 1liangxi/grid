"""Integrated blind test: grid FCFS + idle trend D20/D5."""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_three_coin_portfolio import btc_returns, eth_returns, sol_returns  # noqa: E402
from estimate_active_time import union_seconds  # noqa: E402
from trend_breakout_scan import run_breakout  # noqa: E402


def grid_events(frame, duration_days, coin):
    out = []
    for _, r in frame[frame["dep"]].dropna(subset=["ret"]).iterrows():
        start = r["start"].tz_convert("UTC")
        out.append(
            {
                "start": start,
                "end": start + timedelta(days=duration_days),
                "ret": float(r["ret"]),
                "kind": "grid",
                "coin": coin,
            }
        )
    return out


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


def trend_events():
    out = []
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        daily = load_daily(sym)
        trades = run_breakout(
            daily,
            20,
            5,
            risk_pct=0.01,
            stop_atr=2.0,
            long_only=False,
            ma_filter=True,
            ma_len=200,
            start_ts=pd.Timestamp("2023-01-01", tz="UTC"),
        )
        for t in trades:
            out.append(
                {
                    "start": t["entry_day"],
                    "end": t["exit_day"],
                    "ret": float(t["ret"]),
                    "kind": "trend",
                    "coin": sym,
                }
            )
    return out


def simulate(events):
    active = []
    equity = 1.0
    timeline = []
    accepted = 0

    def close_ended(now):
        nonlocal equity
        still = []
        for end, ret, frac in active:
            if end <= now:
                equity *= 1 + frac * ret
                timeline.append((end, equity))
            else:
                still.append((end, ret, frac))
        return still

    for _, ev in events.iterrows():
        active = close_ended(ev["start"])
        idle = 1.0 - sum(x[2] for x in active)
        if idle > 1e-9:
            active.append((ev["end"], ev["ret"], 1.0))
            accepted += 1
        timeline.append((ev["start"], equity))
        active.sort(key=lambda x: x[0])

    active = close_ended(events["end"].max())
    timeline.append((events["end"].max(), equity))
    eq = np.array([x[1] for x in sorted(timeline)])
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100)
    return (equity - 1) * 100, dd, accepted, len(events)


def main() -> None:
    t0 = time.time()
    grid = pd.DataFrame(
        grid_events(btc_returns(), 7, "BTC")
        + grid_events(sol_returns(), 3, "SOL")
        + grid_events(eth_returns(), 3, "ETH")
    )
    trend = pd.DataFrame(trend_events())
    events = pd.concat([grid, trend], ignore_index=True)
    events["kind_rank"] = events["kind"].map({"grid": 0, "trend": 1})
    events = events.sort_values(["start", "kind_rank"]).reset_index(drop=True)
    print(f"grid events={len(grid)} trend events={len(trend)} total={len(events)}", flush=True)
    cum, dd, accepted, total = simulate(events)
    print(f"\n=== integrated blind test ===", flush=True)
    print(f"cum={cum:+.2f}% dd={dd:.2f}% accepted={accepted}/{total}", flush=True)

    # coverage of accepted events can't be easily recovered; compute union of all events is overstatement.
    # Re-simulate intervals for accepted events is omitted for brevity.
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
