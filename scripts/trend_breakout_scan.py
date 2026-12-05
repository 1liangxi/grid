"""Donchian breakout scan: entry window / bar scale (daily vs 4h) on BTC & ETH."""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import load_1m, build_features, wilder  # noqa: E402

TAKER_FEE = 0.0004
FUNDING = 0.0000125


def run_breakout(
    bars: pd.DataFrame,
    n: int,
    exit_n: int | None = None,
    risk_pct: float = 0.01,
    stop_atr: float = 2.0,
    long_only: bool = False,
    ma_filter: bool = False,
    ma_len: int = 200,
    start_ts: pd.Timestamp | None = None,
    funding_rate: float = FUNDING,
) -> list[dict]:
    d = bars.copy()
    c = d["close"]
    tr = pd.Series(
        np.maximum(
            d["high"] - d["low"],
            np.maximum((d["high"] - c.shift(1)).abs(), (d["low"] - c.shift(1)).abs()),
        ),
        index=d.index,
    )
    d["atr"] = wilder(tr, 14)
    d["hh"] = d["high"].rolling(n).max().shift(1)
    d["ll"] = d["low"].rolling(n).min().shift(1)
    d["xh"] = d["high"].rolling(exit_n or max(2, n // 2)).max().shift(1)
    d["xl"] = d["low"].rolling(exit_n or max(2, n // 2)).min().shift(1)
    if ma_filter:
        d["ma"] = d["close"].rolling(ma_len).mean().shift(1)

    trades: list[dict] = []
    equity = 10_000.0
    pos = None
    for i in range(1, len(d)):
        o, hi, lo, cl = (
            float(d["open"].iloc[i]),
            float(d["high"].iloc[i]),
            float(d["low"].iloc[i]),
            float(d["close"].iloc[i]),
        )
        prev = d.iloc[i - 1]
        if pd.isna(prev["hh"]) or pd.isna(prev["atr"]):
            continue
        if pos is None:
            if start_ts is not None and d.index[i] < start_ts:
                continue
            up = prev["close"] > prev["hh"]
            dn = prev["close"] < prev["ll"]
            if ma_filter and pd.notna(prev["ma"]):
                up = up and prev["close"] > prev["ma"]
                dn = dn and prev["close"] < prev["ma"]
            if up:
                side = 1.0
            elif not long_only and dn:
                side = -1.0
            else:
                continue
            qty = (risk_pct * equity) / (stop_atr * prev["atr"])
            entry = o
            stop = entry - side * stop_atr * prev["atr"]
            pos = {"side": side, "qty": qty, "entry": entry, "stop": stop, "day": d.index[i], "equity": equity}
            continue

        stop_hit = (pos["side"] == 1 and lo <= pos["stop"]) or (
            pos["side"] == -1 and hi >= pos["stop"]
        )
        exit_price = None
        if stop_hit:
            exit_price = pos["stop"]
        elif pos["side"] == 1 and cl < prev["xl"]:
            exit_price = cl
        elif pos["side"] == -1 and cl > prev["xh"]:
            exit_price = cl
        if exit_price is None:
            continue

        entry_n = pos["qty"] * pos["entry"]
        exit_n_v = pos["qty"] * exit_price
        fees = entry_n * TAKER_FEE + exit_n_v * TAKER_FEE
        hours = (d.index[i] - pos["day"]).total_seconds() / 3600.0
        funding = entry_n * funding_rate * hours
        gross = pos["qty"] * (exit_price - pos["entry"]) * pos["side"]
        pnl = gross - fees - funding
        trades.append({
            "entry_day": pos["day"], "exit_day": d.index[i], "side": pos["side"],
            "hours": hours, "pnl": pnl, "ret": pnl / equity,
            "equity_at_entry": pos["equity"],
            "qty": pos["qty"],
            "entry": pos["entry"],
        })
        equity += pnl
        pos = None
    return trades


def agg(trades: list[dict], year: int | None = None) -> dict:
    sel = [t for t in trades if year is None or t["exit_day"].year == year]
    if not sel:
        return {"n": 0, "cum": np.nan, "dd": np.nan}
    rets = [t["ret"] for t in sel]
    eq = np.cumprod(1 + np.array(rets)) * 10_000
    peak = np.maximum.accumulate(eq)
    return {
        "n": len(sel),
        "cum": float(np.prod(1 + np.array(rets)) - 1),
        "dd": float(((eq - peak) / peak).min()),
    }


def main() -> None:
    symbol = sys.argv[1] if len(sys.argv) > 1 else "BTCUSDT"
    df1m = load_1m(symbol)
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    daily = h.resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    h4 = h.resample("4h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()

    cfgs = [
        ("日线 突破10/退5", daily, 10, 5),
        ("日线 突破20/退10", daily, 20, 10),
        ("日线 突破40/退20", daily, 40, 20),
        ("日线 D20 + 200MA过滤", daily, 20, 10),
        ("日线 D40 + 200MA过滤", daily, 40, 20),
        ("4h 突破20/退10", h4, 20, 10),
        ("4h 突破40/退20", h4, 40, 20),
        ("4h 突破60/退30", h4, 60, 30),
        ("4h D40 + 200MA过滤", h4, 40, 20),
        ("4h D60 + 200MA过滤", h4, 60, 30),
    ]
    print(f"=== {symbol} 唐奇安突破扫描（1% 风险，双向）===")
    for label, bars, n, x in cfgs:
        trades = run_breakout(bars, n, x, ma_filter=("200MA" in label))
        line = f"{label:<16} n={len(trades):>3}"
        for year in (2025, 2026, None):
            a = agg(trades, year)
            if a["n"]:
                line += f" | {year or 'all'}: {a['cum']*100:+7.2f}% dd={a['dd']*100:5.1f}%"
        print(line)


if __name__ == "__main__":
    main()
