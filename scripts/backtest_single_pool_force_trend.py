"""Single capital pool: grid priority, force-close trend on grid entry."""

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
    active = []  # dict end,ret,kind,start
    equity = 1.0
    timeline = []
    accepted = 0

    def close_ended(now):
        nonlocal equity
        still = []
        for pos in active:
            if pos["end"] <= now:
                equity *= 1 + pos["ret"]
                timeline.append((pos["end"], equity))
            else:
                still.append(pos)
        return still

    for _, ev in events.iterrows():
        active = close_ended(ev["start"])
        if ev["kind"] == "grid":
            # force-close any trend using linear partial return
            still = []
            for pos in active:
                if pos["kind"] == "trend":
                    total = (pos["end"] - pos["start"]).total_seconds()
                    elapsed = (ev["start"] - pos["start"]).total_seconds()
                    frac = np.clip(elapsed / total if total else 0.0, 0.0, 1.0)
                    equity *= 1 + pos["ret"] * frac
                    timeline.append((ev["start"], equity))
                else:
                    still.append(pos)
            active = still
            if 1.0 - sum(0.0 for _ in active) > 1e-9:
                active.append(
                    {
                        "start": ev["start"],
                        "end": ev["end"],
                        "ret": ev["ret"],
                        "kind": "grid",
                    }
                )
                accepted += 1
        else:
            # trend can enter only if no active positions
            if not active:
                active.append(
                    {
                        "start": ev["start"],
                        "end": ev["end"],
                        "ret": ev["ret"],
                        "kind": "trend",
                    }
                )
                accepted += 1
        timeline.append((ev["start"], equity))
        active.sort(key=lambda x: x["end"])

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
    print(f"grid={len(grid)} trend={len(trend)} total={len(events)}", flush=True)
    cum, dd, accepted, total = simulate(events)
    print(f"\n=== single pool + forced trend exit ===", flush=True)
    print(f"cum={cum:+.2f}% dd={dd:.2f}% accepted={accepted}/{total}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
