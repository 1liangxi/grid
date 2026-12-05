"""Trend leg v2: compression breakout with confirmation + MA filter + wider
exit (BTC daily, 2020-2026).

Idea: low-volatility compression (10d range/close in [4%,10%] and 10d ER < 0.35,
causal, through yesterday) -> breakout of the prior 10d high/low by a buffer ->
2-day close confirmation -> only in the direction of the 50-day MA -> exit by
Chandelier (k=3/4) or close below 10-day low. One position at a time, risk 1%,
taker fees 0.04% both sides.

Pre-registered candidates (4): buffer {0.2%,0.5%} x exit {k3, k4, ll10}.
Validation: walk-forward (select on prior 3y by training profit factor, blind
test 2023-2026); report full-sample stats + per-combo plateau.

Usage:
  python scripts/backtest_trend_breakout.py
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_step3_detector import load_btc_1m  # noqa: E402

CAP = 10_000.0
TAKER_FEE = 0.0004
TEST_YEARS = (2023, 2024, 2025, 2026)
GRID = [
    (0.005, "k3"),
    (0.005, "k4"),
    (0.005, "ll10"),
    (0.002, "ll10"),
]


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def build_features(d: pd.DataFrame) -> pd.DataFrame:
    c, h, l = d["close"], d["high"], d["low"]
    tr = pd.Series(
        np.maximum(
            h - l,
            np.maximum((h - c.shift(1)).abs(), (l - c.shift(1)).abs()),
        ),
        index=d.index,
    )
    d["atr14"] = wilder(tr, 14)
    d["rng10"] = (h.rolling(10).max() - l.rolling(10).min()) / c
    lr = np.log(c / c.shift(1))
    d["er10"] = lr.rolling(10).sum().abs() / lr.abs().rolling(10).sum()
    d["hh10"] = h.rolling(10).max()
    d["ll10"] = l.rolling(10).min()
    d["sma50"] = c.rolling(50).mean()
    return d


def run_trend(d: pd.DataFrame, buffer: float, exit_mode: str) -> dict:
    c, h, l = d["close"].to_numpy(), d["high"].to_numpy(), d["low"].to_numpy()
    atr = d["atr14"].to_numpy()
    # causal compression/breakout: use data through yesterday
    compr = (
        (d["rng10"].shift(1) >= 0.04)
        & (d["rng10"].shift(1) <= 0.10)
        & (d["er10"].shift(1) < 0.35)
    ).to_numpy()
    hh_prev = d["hh10"].shift(1).to_numpy()
    ll_prev = d["ll10"].shift(1).to_numpy()
    sma50 = d["sma50"].to_numpy()
    long_break = compr & (c > hh_prev * (1 + buffer))
    short_break = compr & (c < ll_prev * (1 - buffer))
    ma_long = c > sma50
    ma_short = c < sma50
    ll10_prev = d["ll10"].shift(1).to_numpy()
    hh10_prev = d["hh10"].shift(1).to_numpy()

    equity = CAP
    pos = None
    pending: int | None = None
    trades = []
    eq_path = np.full(len(c), np.nan)
    for i in range(len(c)):
        if pos is None:
            if pending is None:
                if long_break[i]:
                    pending = 1
                elif short_break[i]:
                    pending = -1
            else:
                if pending == 1 and long_break[i] and ma_long[i]:
                    k_atr = 3.0 if exit_mode == "k3" else 4.0
                    stop_dist = max(k_atr * atr[i], 1e-9)
                    qty = 0.01 * equity / stop_dist
                    pos = {"side": 1, "entry": c[i], "qty": qty, "extreme": h[i],
                           "stop": c[i] - k_atr * atr[i], "i": i}
                elif pending == -1 and short_break[i] and ma_short[i]:
                    k_atr = 3.0 if exit_mode == "k3" else 4.0
                    stop_dist = max(k_atr * atr[i], 1e-9)
                    qty = 0.01 * equity / stop_dist
                    pos = {"side": -1, "entry": c[i], "qty": qty, "extreme": l[i],
                           "stop": c[i] + k_atr * atr[i], "i": i}
                pending = None
            if pos is None and pending is None:
                if long_break[i]:
                    pending = 1
                elif short_break[i]:
                    pending = -1
        else:
            exit_px = None
            if exit_mode == "ll10":
                if pos["side"] == 1 and c[i] < ll10_prev[i]:
                    exit_px = c[i]
                elif pos["side"] == -1 and c[i] > hh10_prev[i]:
                    exit_px = c[i]
            else:
                k_atr = 3.0 if exit_mode == "k3" else 4.0
                if pos["side"] == 1:
                    pos["extreme"] = max(pos["extreme"], h[i])
                    pos["stop"] = pos["extreme"] - k_atr * atr[i]
                    if l[i] <= pos["stop"]:
                        exit_px = pos["stop"]
                else:
                    pos["extreme"] = min(pos["extreme"], l[i])
                    pos["stop"] = pos["extreme"] + k_atr * atr[i]
                    if h[i] >= pos["stop"]:
                        exit_px = pos["stop"]
            if exit_px is not None:
                gross = (exit_px - pos["entry"]) * pos["qty"] * pos["side"]
                fees = (pos["entry"] * pos["qty"] + exit_px * pos["qty"]) * TAKER_FEE
                pnl = gross - fees
                equity += pnl
                trades.append(
                    {
                        "entry_i": pos["i"], "exit_i": i,
                        "side": pos["side"],
                        "entry": pos["entry"], "exit": exit_px,
                        "pnl": pnl, "ret": pnl / equity_before(pos, equity, pnl),
                    }
                )
                pos = None
        eq_path[i] = equity
    # mark open position to close
    if pos is not None:
        exit_px = c[-1]
        gross = (exit_px - pos["entry"]) * pos["qty"] * pos["side"]
        fees = (pos["entry"] * pos["qty"] + exit_px * pos["qty"]) * TAKER_FEE
        equity += gross - fees
        trades.append({"entry_i": pos["i"], "exit_i": len(c) - 1, "side": pos["side"],
                       "entry": pos["entry"], "exit": exit_px, "pnl": gross - fees, "ret": None})
    eq_path = pd.Series(eq_path, index=d.index).ffill().fillna(CAP)
    peak = eq_path.cummax()
    dd = -float(((eq_path - peak) / peak).min()) * 100
    ret = equity / CAP - 1
    return {"trades": trades, "equity": equity, "ret_pct": ret * 100, "dd_pct": dd,
            "n": len(trades)}


def equity_before(pos, equity, pnl):
    return equity - pnl


def main() -> None:
    df1m = load_btc_1m()
    d = df1m.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    d = build_features(d)
    d["year"] = d.index.tz_convert("Asia/Shanghai").year

    print("=== 压缩突破趋势腿（全样本 2020-2026） ===")
    full = {}
    for b, em in GRID:
        r = run_trend(d, b, em)
        full[(b, em)] = r
        pf = sum(t["pnl"] for t in r["trades"] if t["pnl"] > 0) / abs(
            sum(t["pnl"] for t in r["trades"] if t["pnl"] < 0)
        ) if any(t["pnl"] < 0 for t in r["trades"]) else float("inf")
        wins = sum(1 for t in r["trades"] if t["pnl"] > 0)
        print(
            f"buffer={b*100:.1f}% {em}: 净收益 {r['ret_pct']:+.2f}% | 回撤 {r['dd_pct']:.2f}% "
            f"| {r['n']} 笔 | 胜率 {wins/max(r['n'],1)*100:.0f}% | 盈亏比 {pf:.2f}"
        )

    print("\n=== 滚动前推（训练=过去3年，按训练盈亏比选参，盲测） ===")
    oos = 1.0
    for ty in TEST_YEARS:
        train = d[d["year"].isin(range(ty - 3, ty))]
        test = d[d["year"] == ty]
        best, best_pf = None, -1
        for b, em in GRID:
            r = run_trend(train, b, em)
            wins = sum(t["pnl"] for t in r["trades"] if t["pnl"] > 0)
            losses = abs(sum(t["pnl"] for t in r["trades"] if t["pnl"] < 0))
            pf = wins / losses if losses > 0 else float("inf")
            if pf > best_pf:
                best, best_pf = (b, em), pf
        b, em = best
        r = run_trend(test, b, em)
        oos *= 1 + r["ret_pct"] / 100
        print(f"测试 {ty}: 选中 buffer={b*100:.1f}% {em} (训练盈亏比 {best_pf:.2f}) "
              f"-> 盲测 {r['ret_pct']:+.2f}% ({r['n']} 笔)")
    print(f"\n滚动前推累计（2023-2026）: {(oos-1)*100:+.2f}%")

    out = os.path.join(ROOT, "output", "backtest_trend_breakout.csv")
    pd.DataFrame(
        [
            {"buffer": b * 100, "exit": em, "ret_pct": r["ret_pct"], "dd_pct": r["dd_pct"], "n": r["n"]}
            for (b, em), r in full.items()
        ]
    ).to_csv(out, index=False)
    print(f"\nsaved -> {out}")


if __name__ == "__main__":
    main()
