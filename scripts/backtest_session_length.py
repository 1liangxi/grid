"""Diagnostic: does a SHORTER re-anchor session make ETH/SOL ranges grid-profitable?

The weekly grid may mismatch ETH/SOL ranges if their range episodes are shorter
than a week. This test runs the same grid skeleton with session lengths
{3, 5, 7} days, deploying only in EX-POST range months (per-coin monthly
regime classification), with cooldown/dist overlay.

Usage:
  python scripts/backtest_session_length.py
"""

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

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
SESSION_DAYS = (3, 5, 7)


def load_1m(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn, params=(symbol,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert("Asia/Shanghai")
    return df.sort_values("ts_utc").reset_index(drop=True)


def run_sessions(symbol: str, n_days: int) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))

    start = df1m["ts_cn"].min().normalize()
    end = df1m["ts_cn"].max()
    rows = []
    cur = start
    while cur + timedelta(days=n_days) <= end:
        sub = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < cur + timedelta(days=n_days))]
        if len(sub) < 500:
            cur += timedelta(days=n_days)
            continue
        rng72 = float(f["rng72"].asof(cur.tz_convert("UTC") - timedelta(hours=1)))
        width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub), CAP, 10, width, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
            lock_levels=6, disaster_buffer=0.06,
        )
        rows.append(
            {
                "start": cur,
                "month": cur.strftime("%Y-%m"),
                "ret": res["net_pnl_pct"] / 100.0,
                "close": float(sub["close"].iloc[-1]),
                "stopped": bool(res["stopped"]),
            }
        )
        cur += timedelta(days=n_days)
    return pd.DataFrame(rows)


def overlay(rows: pd.DataFrame, raw: np.ndarray) -> np.ndarray:
    out = np.zeros(len(rows), dtype=bool)
    last_stop = -10**9
    stop_close = None
    prev = None
    stopped = rows["stopped"].to_numpy()
    for i, row in enumerate(rows.itertuples()):
        ok = bool(raw[i])
        if i - last_stop <= 1:
            ok = False
        if ok and stop_close is not None and prev is not None:
            if abs(prev / stop_close - 1) < 0.05:
                ok = False
        if ok:
            out[i] = True
            if stopped[i]:
                last_stop = i
                stop_close = row.close
        prev = row.close
    return out


def main() -> None:
    t0 = time.time()
    Q = "\u533a\u95f4"
    for sym, fname in [("BTCUSDT", "monthly_regime_btcusdt.csv"),
                       ("ETHUSDT", "monthly_regime_ethusdt.csv"),
                       ("SOLUSDT", "monthly_regime_solusdt.csv")]:
        gt = pd.read_csv(os.path.join(ROOT, "output", fname))
        rm = set(gt.loc[gt["type"] == Q, "month"])
        print(f"\n=== {sym}：不同重锚周期 × 事后真区间月 ===")
        for n in SESSION_DAYS:
            rows = run_sessions(sym, n)
            mask = rows["month"].isin(rm)
            dep = overlay(rows, mask.to_numpy())
            ret = np.where(dep, rows["ret"].to_numpy(), 0.0)
            eq = np.cumprod(1 + ret)
            cum = float(eq[-1] - 1) * 100
            peak = np.maximum.accumulate(eq)
            dd = -float(np.min((eq - peak) / peak)) * 100
            years = {}
            rows["year"] = rows["start"].dt.year
            for y in range(2020, 2027):
                m = rows["year"] == y
                if not m.any():
                    continue
                r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)[m]
                years[y] = round(float((1 + r).prod() - 1) * 100, 2)
            print(f"  {n}天: 真区间累计 {cum:+.2f}% | DD {dd:.2f}% | 部署{int(dep.sum())} | 逐年{years}",
                  flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
