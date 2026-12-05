# --- LOAD-BEARING despite the name ------------------------------
# Imported at MODULE IMPORT TIME by `live_trading/simulate_local.py`.
# Removing, renaming or moving this file breaks the live engine, not just
# a research script: the import sits at the top of the importing module,
# unconditionally, after `scripts/` is added to `sys.path`. The name says
# 'backtest' because that is how it started, not because that is all it is.
#
# Declared in `scripts/check_doc_truth.py` (LIVE_SURFACE_IMPORTS and
# DYNAMIC_REQUIREMENTS); a new cross-boundary import fails CI.
# --------------------------------------------------------------
"""Exact single-pool forced-trend-exit backtest."""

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
from trend_breakout_scan import TAKER_FEE, FUNDING, run_breakout  # noqa: E402


def grid_events(frame, duration_days):
    out = []
    for _, r in frame[frame["dep"]].dropna(subset=["ret"]).iterrows():
        start = r["start"].tz_convert("UTC")
        out.append({"start": start, "end": start + timedelta(days=duration_days), "ret": float(r["ret"]), "kind": "grid"})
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
    daily_by_coin = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        daily = load_daily(sym)
        daily_by_coin[sym] = daily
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
                    "qty": t["qty"],
                    "entry": t["entry"],
                    "side": t["side"],
                    "equity_at_entry": t["equity_at_entry"],
                }
            )
    return out, daily_by_coin


def forced_ret(pos, force_day, daily_by_coin):
    daily = daily_by_coin[pos["coin"]]
    idx = daily.index.asof(force_day)
    if pd.isna(idx):
        return 0.0
    close = float(daily.loc[idx, "close"])
    entry_n = pos["qty"] * pos["entry"]
    exit_n = pos["qty"] * close
    fees = entry_n * TAKER_FEE + exit_n * TAKER_FEE
    hours = max(0.0, (force_day - pos["start"]).total_seconds() / 3600.0)
    funding = entry_n * FUNDING * hours
    pnl = pos["qty"] * (close - pos["entry"]) * pos["side"] - fees - funding
    return pnl / pos["equity_at_entry"]


def simulate(events, daily_by_coin):
    active = []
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
            still = []
            for pos in active:
                if pos["kind"] == "trend":
                    r = forced_ret(pos, ev["start"], daily_by_coin)
                    equity *= 1 + r
                    timeline.append((ev["start"], equity))
                else:
                    still.append(pos)
            active = still
            active.append({"start": ev["start"], "end": ev["end"], "ret": ev["ret"], "kind": "grid"})
            accepted += 1
        else:
            if not active:
                active.append(ev.to_dict())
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
        grid_events(btc_returns(), 7)
        + grid_events(sol_returns(), 3)
        + grid_events(eth_returns(), 3)
    )
    trend_list, daily_by_coin = trend_events()
    trend = pd.DataFrame(trend_list)
    events = pd.concat([grid, trend], ignore_index=True)
    events["kind_rank"] = events["kind"].map({"grid": 0, "trend": 1})
    events = events.sort_values(["start", "kind_rank"]).reset_index(drop=True)
    cum, dd, accepted, total = simulate(events, daily_by_coin)
    print(f"grid={len(grid)} trend={len(trend)} total={len(events)}", flush=True)
    print(f"\nexact single-pool forced trend: cum={cum:+.2f}% dd={dd:.2f}% accepted={accepted}/{total}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
