"""Daily-timescale calm grid: deploy a 1-day grid only after consecutive calm
days (causal), walk-forward validated.

Daily calm = (daily range <= rolling median) & (daily |return| <= rolling
median). Candidates: past 2 or 3 consecutive calm days. Ex-post ceiling =
deploy only days that end calm. Sessions = 1-day grid (10 levels, width
clip(rng72,2%,6%), lockdown 6, disaster 6%, baseline funding).

Usage:
  python scripts/backtest_daily_calm.py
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
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)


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


def build_daily(symbol: str, expansion_buffer: float = 0.0) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    rows = []
    d0 = df1m["ts_cn"].min().normalize()
    end = df1m["ts_cn"].max()
    cur = d0
    while cur <= end:
        sub = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < cur + timedelta(days=1))]
        if len(sub) < 300:
            cur += timedelta(days=1)
            continue
        rng72 = float(f["rng72"].asof(cur.tz_convert("UTC") - timedelta(hours=1)))
        width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub), CAP, 10, width, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
            lock_levels=6, disaster_buffer=0.06, expansion_buffer=expansion_buffer,
        )
        hi, lo, cl = float(sub["high"].max()), float(sub["low"].min()), float(sub["close"].iloc[-1])
        lr = abs(float(sub["close"].iloc[-1]) / float(sub["open"].iloc[0]) - 1)
        rows.append(
            {
                "start": cur, "ret": res["net_pnl_pct"] / 100.0,
                "close": cl, "stopped": bool(res["stopped"]),
                "rng": (hi - lo) / cl, "absret": lr,
            }
        )
        cur += timedelta(days=1)
    df = pd.DataFrame(rows)
    w = 52
    med_rng = df["rng"].rolling(w, min_periods=20).median()
    med_ret = df["absret"].rolling(w, min_periods=20).median()
    df["calm"] = ((df["rng"] <= med_rng) & (df["absret"] <= med_ret)).astype(int)
    df["year"] = df["start"].dt.year
    return df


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


def period_cum(rows: pd.DataFrame, dep: np.ndarray, years) -> float:
    m = np.isin(rows["year"], years)
    r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)[m]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    daily = {}
    buffers = (0.0, 0.0075, 0.01, 0.0125, 0.015, 0.0175, 0.02)
    for buf in buffers:
        daily[buf] = {}
        for sym in symbols:
            print(f"building {sym} daily grid (exit={buf*100:.1f}%) ...", flush=True)
            daily[buf][sym] = build_daily(sym, expansion_buffer=buf)

    for sym in symbols:
        print(f"\n=== {sym}：日级平静网格 + 快速退出（连续3天平静后部署） ===")
        for buf in buffers:
            df = daily[buf][sym]
            calm_run = df["calm"].to_numpy()
            deploy = np.zeros(len(df), dtype=bool)
            for i in range(3, len(df)):
                if calm_run[i - 3:i].all():
                    deploy[i] = True
            dep = overlay(df, deploy)
            prec = float(df.loc[dep, "calm"].mean()) if dep.any() else np.nan
            print(f"  exit={buf*100:.1f}%: 全样本 {period_cum(df, dep, range(2020, 2027)):+.2f}% "
                  f"| 盲测 {period_cum(df, dep, TEST_YEARS):+.2f}% | 部署{int(dep.sum())}天 "
                  f"| P(平静|部署)={prec*100:.0f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
