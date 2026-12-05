"""Round-2 engines: Turtle pyramiding + MA-direction-biased grid."""

from __future__ import annotations

import os
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import wilder  # noqa: E402
from backtest_grid import run_neutral_live, run_long_live, CN_TZ  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402

TAKER_FEE = 0.0004
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
START_MS = 1735689600000
CAP = 10_000.0
NL = 21


def load_data(symbol: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    import sqlite3

    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= ? ORDER BY ts_utc",
        conn, params=(symbol, START_MS),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    h = df.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    return df, h


def run_turtle_pyramid(
    bars: pd.DataFrame, n: int = 20, exit_n: int = 10,
    risk_per_unit: float = 0.01, max_units: int = 4, add_step: float = 0.5,
    reentry_block_days: int = 10,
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
    d["xh"] = d["high"].rolling(exit_n).max().shift(1)
    d["xl"] = d["low"].rolling(exit_n).min().shift(1)

    trades: list[dict] = []
    equity = CAP
    pos: list[dict] = []  # units: side, qty, entry, stop
    entry_day = None
    last_stop_i = -10**9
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
        side = 0.0
        can_enter = i - last_stop_i > reentry_block_days
        if not pos and can_enter and prev["close"] > prev["hh"]:
            side = 1.0
        elif not pos and can_enter and prev["close"] < prev["ll"]:
            side = -1.0

        # pyramiding: add a unit at entry +- add_step*ATR from last unit
        if pos and pos[0]["side"] == 1 and o >= pos[-1]["entry"] + add_step * prev["atr"]:
            if len(pos) < max_units:
                add_unit(pos, o, prev["atr"], risk_per_unit, equity, day=d.index[i])
        elif pos and pos[0]["side"] == -1 and o <= pos[-1]["entry"] - add_step * prev["atr"]:
            if len(pos) < max_units:
                add_unit(pos, o, prev["atr"], risk_per_unit, equity, day=d.index[i])

        if side != 0 and not pos:
            add_unit(pos, o, prev["atr"], risk_per_unit, equity, side=side, day=d.index[i])
            entry_day = d.index[i]

        if not pos:
            continue

        # manage: stop any unit, or reverse-breakout exit all
        exit_price = None
        s = pos[0]["side"]
        if s == 1:
            stops = [u for u in pos if lo <= u["stop"]]
            if stops:
                pnl, fees, hours = settle(stops, [u["stop"] for u in stops], entry_day, d.index[i])
                equity += pnl
                trades.append({"pnl": pnl, "ret": pnl / (equity - pnl), "hours": hours, "exit_day": d.index[i]})
                pos = [u for u in pos if u["stop"] > lo]
                last_stop_i = i
                if not pos or equity <= 500:
                    pos = []
                continue
            if cl < prev["xl"]:
                exit_price = cl
        else:
            stops = [u for u in pos if hi >= u["stop"]]
            if stops:
                pnl, fees, hours = settle(stops, [u["stop"] for u in stops], entry_day, d.index[i])
                equity += pnl
                trades.append({"pnl": pnl, "ret": pnl / (equity - pnl), "hours": hours, "exit_day": d.index[i]})
                pos = [u for u in pos if u["stop"] < hi]
                last_stop_i = i
                if not pos or equity <= 500:
                    pos = []
                continue
            if cl > prev["xh"]:
                exit_price = cl
        if exit_price is not None:
            pnl, fees, hours = settle(pos, [exit_price] * len(pos), entry_day, d.index[i])
            equity += pnl
            trades.append({"pnl": pnl, "ret": pnl / (equity - pnl), "hours": hours, "exit_day": d.index[i]})
            pos = []
    return trades


def add_unit(pos, price, atr, risk_pct, equity, side=None, day=None) -> None:
    side = pos[0]["side"] if pos else side
    qty = (risk_pct * equity) / (2.0 * atr)
    pos.append({"side": side, "qty": qty, "entry": price, "stop": price - side * 2.0 * atr, "day": day})


def settle(pos, exit_prices, entry_day, exit_day):
    qty = sum(u["qty"] for u in pos)
    avg_entry = sum(u["entry"] * u["qty"] for u in pos) / qty
    avg_exit = sum(exit_prices) / len(exit_prices) if len(exit_prices) > 1 else exit_prices[0]
    side = pos[0]["side"]
    entry_n = avg_entry * qty
    exit_n = avg_exit * qty
    fees = entry_n * TAKER_FEE + exit_n * TAKER_FEE
    hours = max((exit_day - entry_day).total_seconds() / 3600.0, 1.0)
    funding = entry_n * FUNDING * hours
    pnl = (avg_exit - avg_entry) * qty * side - fees - funding
    return pnl, fees, hours


def agg(trades: list[dict], year: int | None = None) -> dict:
    sel = [t for t in trades if year is None or t["exit_day"].year == year]
    if not sel:
        return {"n": 0, "cum": np.nan, "dd": np.nan}
    rets = [t["ret"] for t in sel]
    eq = np.cumprod(1 + np.array(rets)) * CAP
    peak = np.maximum.accumulate(eq)
    return {
        "n": len(sel),
        "cum": float(np.prod(1 + np.array(rets)) - 1),
        "dd": float(((eq - peak) / peak).min()),
    }


def main() -> None:
    for symbol in ("BTCUSDT", "ETHUSDT"):
        df1m, h = load_data(symbol)
        daily = h.resample("1D").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}
        ).dropna()
        print(f"=== {symbol} Turtle 金字塔（1%/仓，0.5ATR 加仓，最多4仓）===")
        for label, kw in (
            ("日线 D20", dict(n=20, exit_n=10)),
            ("日线 D40", dict(n=40, exit_n=20)),
            ("日线 D20 max3", dict(n=20, exit_n=10, max_units=3)),
            ("4h D40", dict(n=40, exit_n=20)),
        ):
            bars = daily if label.startswith("日线") else h.resample("4h").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last"}
            ).dropna()
            trades = run_turtle_pyramid(bars, **kw)
            line = f"{label:<18} 仓组={len(trades):>3}"
            for year in (2025, 2026, None):
                a = agg(trades, year)
                if a["n"]:
                    line += f" | {year or 'all'}: {a['cum']*100:+7.2f}% dd={a['dd']*100:5.1f}%"
            print(line)


if __name__ == "__main__":
    main()
