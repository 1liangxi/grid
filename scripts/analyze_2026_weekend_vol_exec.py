"""Analyze BTC weekend volatility by year and 2026 strategy execution counts."""

from __future__ import annotations

import os
import sqlite3
import sys
from datetime import timedelta

import numpy as np
import pandas as pd


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from backtest_single_pool_force_trend_exact import (  # noqa: E402
    forced_ret,
    grid_events,
    trend_events,
)
from backtest_three_coin_portfolio import btc_returns, eth_returns, sol_returns  # noqa: E402


DB = os.path.join(ROOT, "data", "market.db")
CN = "Asia/Shanghai"


def load_btc_daily() -> pd.DataFrame:
    conn = sqlite3.connect(DB)
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='BTCUSDT' AND timeframe='1d' "
        "ORDER BY ts_utc",
        conn,
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df = df.set_index("ts_utc").sort_index()
    df["cn"] = df.index.tz_convert(CN)
    df["year"] = df["cn"].dt.year
    df["weekday"] = df["cn"].dt.weekday
    return df


def weekend_stats(daily: pd.DataFrame) -> pd.DataFrame:
    weekend = daily[daily["weekday"].isin((5, 6))].copy()
    if weekend.empty:
        return pd.DataFrame()
    rows = []
    for sunday, group in weekend.groupby(weekend["cn"].dt.to_period("W-SUN")):
        sub = group
        open_price = float(sub["open"].iloc[0])
        high = float(sub["high"].max())
        low = float(sub["low"].min())
        close = float(sub["close"].iloc[-1])
        rng = (high - low) / open_price
        abs_ret = abs(close / open_price - 1)
        rows.append(
            {
                "weekend": sunday.end_time.normalize(),
                "year": int(sub["year"].iloc[0]),
                "range_pct": rng * 100,
                "abs_ret_pct": abs_ret * 100,
            }
        )
    out = pd.DataFrame(rows)
    return out


def strategy_frames():
    btc = btc_returns()
    sol = sol_returns()
    eth = eth_returns()
    return {
        "BTC": (btc, 7),
        "ETH": (eth, 3),
        "SOL": (sol, 3),
    }


def build_events(frames, trend_list):
    grid_rows = []
    for coin, (frame, duration_days) in frames.items():
        for _, r in frame[frame["dep"]].dropna(subset=["ret"]).iterrows():
            start = r["start"].tz_convert("UTC")
            grid_rows.append(
                {
                    "start": start,
                    "end": start + timedelta(days=duration_days),
                    "ret": float(r["ret"]),
                    "kind": "grid",
                    "coin": coin,
                }
            )
    trend_rows = []
    for t in trend_list:
        trend_rows.append(
            {
                "start": t["start"],
                "end": t["end"],
                "ret": float(t["ret"]),
                "kind": "trend",
                "coin": t["coin"],
                "qty": t["qty"],
                "entry": t["entry"],
                "side": t["side"],
                "equity_at_entry": t["equity_at_entry"],
            }
        )
    events = pd.DataFrame(grid_rows + trend_rows)
    events["kind_rank"] = events["kind"].map({"grid": 0, "trend": 1})
    events = events.sort_values(["start", "kind_rank"]).reset_index(drop=True)
    return events


def simulate_details(events: pd.DataFrame, daily_by_coin) -> list[dict]:
    active: list[dict] = []
    equity = 1.0
    accepted: list[dict] = []

    def close_ended(now):
        nonlocal equity
        still = []
        for pos in active:
            if pos["end"] <= now:
                equity *= 1 + pos["ret"]
            else:
                still.append(pos)
        return still

    for _, ev in events.iterrows():
        active[:] = close_ended(ev["start"])
        if ev["kind"] == "grid":
            still = []
            for pos in active:
                if pos["kind"] == "trend":
                    r = forced_ret(pos, ev["start"], daily_by_coin)
                    equity *= 1 + r
                else:
                    still.append(pos)
            active[:] = still
            active.append(ev.to_dict())
            accepted.append(ev.to_dict())
        else:
            if not active:
                active.append(ev.to_dict())
                accepted.append(ev.to_dict())
        active.sort(key=lambda x: x["end"])
    return accepted


def main() -> None:
    daily = load_btc_daily()
    wk = weekend_stats(daily)

    print("=== BTC 周末波动区间（周六/周日，按周日归属年份） ===")
    if not wk.empty:
        summary = (
            wk.groupby("year")[["range_pct", "abs_ret_pct"]]
            .agg(["count", "median", "mean", "max"])
            .round(3)
        )
        print(summary.to_string())
    else:
        print("无周末数据")

    frames = strategy_frames()
    trend_list, daily_by_coin = trend_events()
    events = build_events(frames, trend_list)

    year_events = events[events["start"].dt.year == 2026].reset_index(drop=True)
    generated = (
        year_events.groupby(["kind", "coin"])
        .size()
        .rename("generated")
        .reset_index()
    )

    accepted = simulate_details(year_events, daily_by_coin)
    accepted_df = pd.DataFrame(accepted)
    accepted_counts = (
        accepted_df.groupby(["kind", "coin"])
        .size()
        .rename("accepted_fcfs")
        .reset_index()
    )

    print("\n=== 2026 年策略事件计数 ===")
    print("生成（信号触发）：")
    print(generated.to_string(index=False))
    print("\n单池 FCFS 实际接受：")
    if accepted_counts.empty:
        print("无")
    else:
        print(accepted_counts.to_string(index=False))
    print(
        f"\n2026 事件总数: {len(year_events)} | FCFS 接受: {len(accepted_df)}"
    )


if __name__ == "__main__":
    main()
