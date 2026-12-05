"""Trend leg: daily D20/D5 + 200MA filter, then optional intraday confirmation.

Compares the frozen daily trend leg (entry at next daily open) with a variant
that waits for an intraday close to confirm the same daily breakout before
entering. Execution/stop simulation is event-driven on 15m or 1h bars so the
comparison does not give the confirmation variant an unfair look-ahead.

Pre-registered confirmation candidates:
  - 15m close breakout, 0bp / 10bp buffer
  - 1h close breakout, 0bp / 10bp buffer

Usage:
  python scripts/backtest_trend_daily_intraday_confirm.py --symbols BTCUSDT --end 2024-06-01
  python scripts/backtest_trend_daily_intraday_confirm.py
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")

CAP = 10_000.0
TAKER_FEE = 0.0004
FUNDING = 0.0000125  # per hour, both sides pay
RISK_PCT = 0.01
STOP_ATR = 2.0
WARMUP_MS = 1_640_995_200_000  # 2022-01-01 UTC, enough for 200MA warmup


def parse_date_arg(value: str | None) -> pd.Timestamp | None:
    return pd.Timestamp(value, tz="UTC") if value else None


def load_1m(symbol: str, end_ms: int | None = None) -> pd.DataFrame:
    conn = sqlite3.connect(DB)
    params: list[object] = [symbol, WARMUP_MS]
    where = "market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= ?"
    if end_ms is not None:
        where += " AND ts_utc < ?"
        params.append(end_ms)
    df = pd.read_sql_query(
        f"SELECT ts_utc, open, high, low, close FROM candles WHERE {where} ORDER BY ts_utc",
        conn,
        params=params,
    )
    conn.close()
    if df.empty:
        return df
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    return df.set_index("ts_utc").sort_index()


def resample_ohlc(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    return (
        df.resample(rule)
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna()
    )


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def build_daily(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    c = d["close"]
    tr = pd.Series(
        np.maximum(
            d["high"] - d["low"],
            np.maximum((d["high"] - c.shift(1)).abs(), (d["low"] - c.shift(1)).abs()),
        ),
        index=d.index,
    )
    d["atr14"] = wilder(tr, 14)
    d["hh20"] = d["high"].rolling(20).max().shift(1)
    d["ll20"] = d["low"].rolling(20).min().shift(1)
    d["hh5"] = d["high"].rolling(5).max().shift(1)
    d["ll5"] = d["low"].rolling(5).min().shift(1)
    d["ma200"] = d["close"].rolling(200).mean().shift(1)
    return d


def run_one(
    daily: pd.DataFrame,
    intraday: pd.DataFrame,
    tf_label: str,
    confirm: bool,
    buffer: float,
    start: pd.Timestamp,
    end: pd.Timestamp | None,
) -> dict:
    """Event-driven trend simulation on `intraday` bars.

    `confirm=False` is the daily-open baseline. `confirm=True` waits for an
    intraday close beyond the same daily breakout level, then enters on the
    next bar open.
    """
    bars = intraday.copy()
    bars["day"] = bars.index.normalize()
    bars = bars[(bars.index >= start)]
    if end is not None:
        bars = bars[bars.index < end]

    equity = CAP
    pos: dict | None = None
    pending_day: pd.Timestamp | None = None
    pending_side: float = 0.0
    pending_break: float = 0.0
    pending_atr: float = 0.0
    trades: list[dict] = []
    eq_path: list[tuple[pd.Timestamp, float]] = []

    last_day: pd.Timestamp | None = None
    prev_day: pd.Timestamp | None = None

    for ts, bar in bars.iterrows():
        day = bar["day"]

        # New day: apply D5 exit at the first bar's open, using completed prior day.
        if last_day is not None and day != last_day and pos is not None:
            exit_sig = False
            exit_px = None
            if pos["side"] > 0 and last_day in daily.index:
                if float(daily.loc[last_day, "close"]) < float(daily.loc[last_day, "ll5"]):
                    exit_sig = True
            elif pos["side"] < 0 and last_day in daily.index:
                if float(daily.loc[last_day, "close"]) > float(daily.loc[last_day, "hh5"]):
                    exit_sig = True
            if exit_sig:
                exit_px = float(bar["open"])
                entry_n = pos["qty"] * pos["entry"]
                exit_n = pos["qty"] * exit_px
                fees = entry_n * TAKER_FEE + exit_n * TAKER_FEE
                hours = max(0.0, (ts - pos["entry_ts"]).total_seconds() / 3600.0)
                funding = entry_n * FUNDING * hours
                pnl = pos["qty"] * (exit_px - pos["entry"]) * pos["side"] - fees - funding
                equity += pnl
                trades.append(
                    {
                        "entry_ts": pos["entry_ts"],
                        "exit_ts": ts,
                        "side": pos["side"],
                        "hours": hours,
                        "pnl": pnl,
                        "ret": pnl / (equity - pnl),
                        "exit_reason": "D5",
                    }
                )
                pos = None

        # Entry decisions are made only when flat.
        if pos is None:
            # Candidate from the previous daily bar.
            if last_day is not None and last_day in daily.index and pending_day != day:
                prev = daily.loc[last_day]
                if pd.notna(prev["hh20"]) and pd.notna(prev["atr14"]):
                    prev_close = float(prev["close"])
                    side = 0.0
                    if prev_close > float(prev["hh20"]) and prev_close > float(prev["ma200"]):
                        side = 1.0
                        brk = float(prev["hh20"]) * (1 + buffer)
                    elif prev_close < float(prev["ll20"]) and prev_close < float(prev["ma200"]):
                        side = -1.0
                        brk = float(prev["ll20"]) * (1 - buffer)
                    if side != 0.0:
                        pending_day = day
                        pending_side = side
                        pending_break = brk
                        pending_atr = float(prev["atr14"])

            if pending_day == day:
                if not confirm:
                    # Baseline: enter at first bar open of the signal day.
                    entry = float(bar["open"])
                    stop = entry - pending_side * STOP_ATR * pending_atr
                    qty = (RISK_PCT * equity) / (STOP_ATR * pending_atr)
                    pos = {
                        "side": pending_side,
                        "qty": qty,
                        "entry": entry,
                        "entry_ts": ts,
                        "stop": stop,
                    }
                else:
                    confirmed = (
                        (pending_side > 0 and float(bar["close"]) > pending_break)
                        or (pending_side < 0 and float(bar["close"]) < pending_break)
                    )
                    if confirmed:
                        # Enter next bar. If this is the last bar of the day, skip.
                        nxt = bars.index[(bars.index > ts) & (bars["day"] == day)]
                        if len(nxt):
                            nts = nxt[0]
                            nbar = bars.loc[nts]
                            entry = float(nbar["open"])
                            stop = entry - pending_side * STOP_ATR * pending_atr
                            qty = (RISK_PCT * equity) / (STOP_ATR * pending_atr)
                            pos = {
                                "side": pending_side,
                                "qty": qty,
                                "entry": entry,
                                "entry_ts": nts,
                                "stop": stop,
                            }
                        pending_day = None

        # Stop management after any entry (including an entry made above).
        if pos is not None and ts >= pos["entry_ts"]:
            stop_hit = (pos["side"] > 0 and float(bar["low"]) <= pos["stop"]) or (
                pos["side"] < 0 and float(bar["high"]) >= pos["stop"]
            )
            if stop_hit:
                exit_px = pos["stop"]
                entry_n = pos["qty"] * pos["entry"]
                exit_n = pos["qty"] * exit_px
                fees = entry_n * TAKER_FEE + exit_n * TAKER_FEE
                hours = max(0.0, (ts - pos["entry_ts"]).total_seconds() / 3600.0)
                funding = entry_n * FUNDING * hours
                pnl = pos["qty"] * (exit_px - pos["entry"]) * pos["side"] - fees - funding
                equity += pnl
                trades.append(
                    {
                        "entry_ts": pos["entry_ts"],
                        "exit_ts": ts,
                        "side": pos["side"],
                        "hours": hours,
                        "pnl": pnl,
                        "ret": pnl / (equity - pnl),
                        "exit_reason": "stop",
                    }
                )
                pos = None

        if last_day is None or day != last_day:
            prev_day = last_day
            last_day = day

        eq_path.append((ts, equity))

    # Mark any open position to final close.
    if pos is not None:
        last_bar = bars.iloc[-1]
        exit_px = float(last_bar["close"])
        entry_n = pos["qty"] * pos["entry"]
        exit_n = pos["qty"] * exit_px
        fees = entry_n * TAKER_FEE + exit_n * TAKER_FEE
        hours = max(0.0, (last_bar.name - pos["entry_ts"]).total_seconds() / 3600.0)
        funding = entry_n * FUNDING * hours
        pnl = pos["qty"] * (exit_px - pos["entry"]) * pos["side"] - fees - funding
        equity += pnl
        trades.append(
            {
                "entry_ts": pos["entry_ts"],
                "exit_ts": last_bar.name,
                "side": pos["side"],
                "hours": hours,
                "pnl": pnl,
                "ret": pnl / (equity - pnl),
                "exit_reason": "eod",
            }
        )

    eq = pd.Series(
        [v for _, v in eq_path],
        index=[t for t, _ in eq_path],
    ).reindex(bars.index).ffill().fillna(CAP)
    peak = eq.cummax()
    dd = -float(((eq - peak) / peak).min()) * 100 if len(eq) else 0.0
    ret = equity / CAP - 1
    wins = sum(1 for t in trades if t["pnl"] > 0)
    return {
        "label": "baseline" if not confirm else f"{tf_label} confirm {buffer*100:.1f}bp",
        "ret_pct": ret * 100,
        "dd_pct": dd,
        "n": len(trades),
        "win_rate": wins / max(len(trades), 1) * 100,
        "avg_hours": float(np.mean([t["hours"] for t in trades])) if trades else 0.0,
        "trades": trades,
    }


def run_symbol(
    symbol: str,
    start: pd.Timestamp,
    end: pd.Timestamp | None,
    timeframes: tuple[str, ...] = ("15min", "1h"),
) -> dict:
    end_ms = int(end.timestamp() * 1000) if end is not None else None
    df1m = load_1m(symbol, end_ms)
    if df1m.empty:
        raise RuntimeError(f"no 1m data for {symbol}")
    daily = build_daily(resample_ohlc(df1m, "1D"))
    tf_data: dict[str, pd.DataFrame] = {}
    for tf in timeframes:
        tf_data[tf] = resample_ohlc(df1m, tf)
    del df1m

    variants: list[tuple[bool, float, str]] = [(False, 0.0, timeframes[0])]
    for tf in timeframes:
        for buffer in (0.0, 0.001):
            variants.append((True, buffer, tf))

    rows = []
    for confirm, buffer, tf in variants:
        intraday = tf_data[tf]
        r = run_one(daily, intraday, tf, confirm, buffer, start, end)
        rows.append(r)

    print(f"\n=== {symbol} ===")
    print(
        f"{'策略':<28}{'累计收益%':>12}{'最大回撤%':>10}{'交易数':>7}{'胜率%':>7}{'平均持仓h':>9}"
    )
    for r in rows:
        print(
            f"{r['label']:<28}{r['ret_pct']:>12.2f}{r['dd_pct']:>10.2f}"
            f"{r['n']:>7}{r['win_rate']:>7.1f}{r['avg_hours']:>9.1f}"
        )
    return {"symbol": symbol, "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    parser.add_argument("--start", default="2023-01-01")
    parser.add_argument("--end", default=None)
    args = parser.parse_args()

    start = parse_date_arg(args.start)
    end = parse_date_arg(args.end)
    t0 = time.time()
    results = []
    for sym in args.symbols:
        results.append(run_symbol(sym, start, end))

    print("\n=== 汇总 ===")
    for res in results:
        sym = res["symbol"]
        for r in res["rows"]:
            print(
                f"{sym:<10}{r['label']:<30}{r['ret_pct']:>10.2f}%  "
                f"dd={r['dd_pct']:>6.2f}%  n={r['n']:>3}  win={r['win_rate']:>5.1f}%  "
                f"avg_h={r['avg_hours']:>6.1f}"
            )
    print(f"\n总耗时 {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
