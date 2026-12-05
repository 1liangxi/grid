"""New strategy engines: volume-confirmed breakout + volatility-squeeze breakout.

Both are daily/4h, 1% risk, 2xATR stop, symmetric. BTC and ETH.
"""

from __future__ import annotations

import os
import sqlite3
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import wilder  # noqa: E402

TAKER_FEE = 0.0004
FUNDING = 0.0000125
START_MS = 1735689600000


def load_bars(symbol: str, rule: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close, volume FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= ? ORDER BY ts_utc",
        conn,
        params=(symbol, START_MS),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    d = df.set_index("ts_utc").resample(rule).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    ).dropna()
    return d


def run_engine(
    bars: pd.DataFrame,
    n: int,
    exit_n: int | None = None,
    vol_mult: float | None = None,
    atr_low_pctile: float | None = None,
    risk_pct: float = 0.01,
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
    d["vol_ma"] = d["volume"].rolling(n).mean().shift(1)
    d["atr_rank"] = d["atr"].rolling(20).apply(
        lambda x: (x.iloc[-1] >= x).mean() if len(x) == 20 else np.nan, raw=False
    )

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
        if pd.isna(prev["hh"]) or pd.isna(prev["atr"]) or pd.isna(prev["vol_ma"]):
            continue
        if pos is None:
            up = prev["close"] > prev["hh"]
            dn = prev["close"] < prev["ll"]
            vol_ok = vol_mult is None or prev["volume"] >= vol_mult * prev["vol_ma"]
            atr_ok = atr_low_pctile is None or (pd.notna(prev["atr_rank"]) and prev["atr_rank"] < atr_low_pctile)
            if not (vol_ok and atr_ok):
                up = dn = False
            if up:
                side = 1.0
            elif dn:
                side = -1.0
            else:
                continue
            qty = (risk_pct * equity) / (2.0 * prev["atr"])
            entry = o
            stop = entry - side * 2.0 * prev["atr"]
            pos = {"side": side, "qty": qty, "entry": entry, "stop": stop, "day": d.index[i]}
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
        funding = entry_n * FUNDING * hours
        gross = pos["qty"] * (exit_price - pos["entry"]) * pos["side"]
        pnl = gross - fees - funding
        trades.append({
            "entry_day": pos["day"], "exit_day": d.index[i], "side": pos["side"],
            "pnl": pnl, "ret": pnl / equity,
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
    for symbol in ("BTCUSDT", "ETHUSDT"):
        daily = load_bars(symbol, "1D")
        h4 = load_bars(symbol, "4h")
        cfgs = [
            ("日线 D20 基线", daily, 20, 10, None, None),
            ("日线 D20 + 量>1.3x", daily, 20, 10, 1.3, None),
            ("日线 D20 + 量>1.6x", daily, 20, 10, 1.6, None),
            ("日线 D20 + ATR低20%", daily, 20, 10, None, 0.20),
            ("日线 D20 + 量1.3 + ATR低30%", daily, 20, 10, 1.3, 0.30),
            ("4h D40 + 量1.3 + ATR低30%", h4, 40, 20, 1.3, 0.30),
            ("4h D60 + 量1.3 + ATR低30%", h4, 60, 30, 1.3, 0.30),
        ]
        print(f"=== {symbol} 新引擎（1% 风险）===")
        for label, bars, n, x, vm, ap in cfgs:
            trades = run_engine(bars, n, x, vm, ap)
            line = f"{label:<28} n={len(trades):>3}"
            for year in (2025, 2026, None):
                a = agg(trades, year)
                if a["n"]:
                    line += f" | {year or 'all'}: {a['cum']*100:+7.2f}% dd={a['dd']*100:5.1f}%"
            print(line)


if __name__ == "__main__":
    main()
