"""Causal calm filter: deploy the 3-day grid only when PRIOR session(s) were
calm (volatility clustering), per coin, walk-forward validated.

Signal (causal, known at session start):
  prior session range <= rolling median of prior ranges AND
  prior session ER    <= rolling median of prior ERs
  C1: one prior calm session; C2: two consecutive prior calm sessions.
  rolling window W in {26, 52} sessions.

Same grid skeleton: 3-day sessions, 10 levels, width clip(rng72,2%,6%),
lockdown 6, disaster 6%, cooldown 1 session + 5% distance.
Walk-forward: test years 2023-2026, select on prior 3y by cumulative return.

Usage:
  python scripts/backtest_calm_filter.py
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
WINDOWS = (26, 52)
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


def build_sessions(symbol: str, n_days: int = 3) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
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
        dsub = sub.set_index("ts_utc").resample("1D").agg(
            {"high": "max", "low": "min", "close": "last"}
        ).dropna()
        sess_range = (float(dsub["high"].max()) - float(dsub["low"].min())) / float(
            sub["close"].iloc[-1]
        )
        lr_ = np.log(dsub["close"] / dsub["close"].shift(1)).dropna()
        sess_er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        rows.append(
            {
                "start": cur,
                "ret": res["net_pnl_pct"] / 100.0,
                "close": float(sub["close"].iloc[-1]),
                "stopped": bool(res["stopped"]),
                "rng": sess_range,
                "er": sess_er,
            }
        )
        cur += timedelta(days=n_days)
    return pd.DataFrame(rows)


def causal_signal(rows: pd.DataFrame, w: int, need_2: bool) -> np.ndarray:
    """Causal calm signal at session i using only sessions before i."""
    rng_med = rows["rng"].rolling(w, min_periods=20).median().shift(1)
    er_med = rows["er"].rolling(w, min_periods=20).median().shift(1)
    calm1 = ((rows["rng"].shift(1) <= rng_med) & (rows["er"].shift(1) <= er_med)).fillna(False)
    if need_2:
        return (calm1 & calm1.shift(1)).to_numpy()
    return calm1.to_numpy()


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
    m = np.isin(rows["start"].dt.year, years)
    r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)[m]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    sessions = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        print(f"building {sym} 3-day sessions ...", flush=True)
        sessions[sym] = build_sessions(sym)
        rows = sessions[sym]
        rows["year"] = rows["start"].dt.year

    cands = [(w, need2) for w in WINDOWS for need2 in (False, True)]
    per_coin = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        rows = sessions[sym]
        print(f"\n=== {sym}：因果平静过滤器（滚动前推） ===")
        best_ret = pd.Series(0.0, index=rows["start"])
        for ty in TEST_YEARS:
            train = list(range(ty - 3, ty))
            best, best_c = None, -10**9
            for (w, need2) in cands:
                dep = overlay(rows, causal_signal(rows, w, need2))
                c = period_cum(rows, dep, train)
                if c > best_c:
                    best, best_c = (w, need2), c
            w, need2 = best
            dep = overlay(rows, causal_signal(rows, w, need2))
            m = rows["year"] == ty
            r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)
            best_ret.loc[rows.loc[m, "start"]] = r[m]
            label = f"C{2 if need2 else 1} W{w}"
            print(f"  {ty}: 选中 {label} (训练 {best_c:+.2f}%) -> 盲测 {period_cum(rows, dep, [ty]):+.2f}%",
                  flush=True)
        blind = 1.0
        for ty in TEST_YEARS:
            m = rows["year"] == ty
            r = best_ret.loc[rows.loc[m, "start"]].to_numpy()
            blind *= 1 + float((1 + r).prod() - 1)
        per_coin[sym] = best_ret
        print(f"  {sym} 因果盲测累计（2023-2026）: {(blind-1)*100:+.2f}%")

    # portfolio: equal weights, aligned on session start
    pf = pd.DataFrame({sym: per_coin[sym] for sym in sessions}).dropna()
    pf_mean = pf.mean(axis=1).sort_index()
    eq = (1 + pf_mean.to_numpy()).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = -float(np.min((eq - peak) / peak)) * 100
    print("\n=== 3 币等权组合（因果平静过滤器）===")
    print(f"盲测累计（2023-2026）: {float(eq[-1]-1)*100:+.2f}% | 最大回撤 {dd:.2f}%")
    print("各币盲测收益相关性:", pf.corr().round(3).to_dict())

    out = os.path.join(ROOT, "output", "backtest_calm_filter.csv")
    pd.DataFrame({**{sym: per_coin[sym] for sym in sessions},
                  "portfolio": pf_mean}).reset_index().rename(columns={"index": "start"}).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
