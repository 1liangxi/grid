"""Range-market profit pool + mean-reversion band engine (BTC/ETH).

Part 1: how much swing profit does the market actually offer?
Part 2: SMA20 +/- 2xATR mean reversion (textbook params), 1x, daily bars.
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import (  # noqa: E402
    load_1m,
    build_features,
    wilder,
)

MAKER_FEE = 0.0001
TAKER_FEE = 0.0004


def swing_pool(d: pd.DataFrame) -> dict:
    """Count up/down swings (3-bar pivot) and sum their magnitudes per week."""
    highs, lows = d["high"].values, d["low"].values
    n = len(highs)
    piv_hi, piv_lo = np.zeros(n, dtype=bool), np.zeros(n, dtype=bool)
    for i in range(1, n - 1):
        piv_hi[i] = highs[i] > highs[i - 1] and highs[i] >= highs[i + 1]
        piv_lo[i] = lows[i] < lows[i - 1] and lows[i] <= lows[i + 1]
    pivots = np.where(piv_hi | piv_lo)[0]
    swings: list[float] = []
    for a, b in zip(pivots[:-1], pivots[1:]):
        if b - a < 2:
            continue
        if piv_hi[a] and piv_lo[b]:
            swings.append((lows[b] / highs[a] - 1))
        elif piv_lo[a] and piv_hi[b]:
            swings.append((highs[b] / lows[a] - 1))
    s = pd.Series(swings)
    return {
        "n_swings": len(s),
        "median": float(s.median()),
        "mean": float(s.mean()),
        "q25": float(s.quantile(0.25)),
        "q75": float(s.quantile(0.75)),
        "sum_abs": float(s.abs().sum()),
    }


def run_meanrev(
    d: pd.DataFrame,
    f: pd.DataFrame,
    n: int = 20,
    k: float = 2.0,
    gate_er: float | None = None,
    capital: float = 10_000.0,
) -> list[dict]:
    """Daily mean reversion: close < sma - k*ATR -> long; exit at sma; stop entry-k*ATR.
    Symmetric short. 1x notional, taker fees, no funding (daily bars)."""
    c = d["close"]
    tr = pd.Series(
        np.maximum(
            d["high"] - d["low"],
            np.maximum((d["high"] - c.shift(1)).abs(), (d["low"] - c.shift(1)).abs()),
        ),
        index=d.index,
    )
    d = d.copy()
    d["sma"] = c.rolling(n).mean()
    d["atr"] = wilder(tr, 14)
    d["lo"] = d["sma"] - k * d["atr"]
    d["hi"] = d["sma"] + k * d["atr"]
    fd = f.resample("1D").last()
    d = d.join(fd[["er24"]], how="left")

    trades: list[dict] = []
    pos = None
    equity = capital
    for i in range(1, len(d)):
        o, hi, lo, cl = (
            float(d["open"].iloc[i]),
            float(d["high"].iloc[i]),
            float(d["low"].iloc[i]),
            float(d["close"].iloc[i]),
        )
        prev = d.iloc[i - 1]
        if pd.isna(prev["lo"]) or pd.isna(prev["atr"]):
            continue
        if pos is None:
            if gate_er is not None and pd.notna(prev["er24"]) and prev["er24"] >= gate_er:
                continue
            if cl < prev["lo"]:
                side = 1.0
                entry = o
                stop = entry - k * prev["atr"]
            elif cl > prev["hi"]:
                side = -1.0
                entry = o
                stop = entry + k * prev["atr"]
            else:
                continue
            qty = capital / entry
            pos = {"side": side, "qty": qty, "entry": entry, "stop": stop, "day": d.index[i]}
            continue

        stop_hit = (pos["side"] == 1 and lo <= pos["stop"]) or (
            pos["side"] == -1 and hi >= pos["stop"]
        )
        exit_price = None
        if stop_hit:
            exit_price = pos["stop"]
        elif pos["side"] == 1 and cl > prev["sma"]:
            exit_price = cl
        elif pos["side"] == -1 and cl < prev["sma"]:
            exit_price = cl
        if exit_price is None:
            continue
        entry_n = pos["qty"] * pos["entry"]
        exit_n = pos["qty"] * exit_price
        fees = entry_n * TAKER_FEE + exit_n * TAKER_FEE
        gross = pos["qty"] * (exit_price - pos["entry"]) * pos["side"]
        pnl = gross - fees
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
    symbol = sys.argv[1] if len(sys.argv) > 1 else "BTCUSDT"
    df1m = load_1m(symbol)
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)
    d = h.resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()

    pool = swing_pool(d)
    print(f"=== {symbol} 日线摆动利润池（3日枢轴）===")
    print(pool)

    print("\n=== 均值回归 SMA20 ± 2ATR（1x，taker 费）===")
    for label, gate in (("无门控", None), ("仅 ER<0.35", 0.35), ("仅 ER<0.30", 0.30)):
        trades = run_meanrev(d, f, gate_er=gate)
        line = f"  {label:<10} trades={len(trades):>2}"
        for year in (2025, 2026, None):
            a = agg(trades, year)
            if a["n"]:
                line += f" | {year or 'all'}: {a['cum']*100:+.2f}% dd={a['dd']*100:.1f}%"
        print(line)


if __name__ == "__main__":
    main()
