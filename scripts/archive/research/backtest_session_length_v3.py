"""Diagnostic v3: per-coin ADAPTIVE range definition + grid variants.

Addresses the user's challenge: ETH/SOL ranges must be grid-suitable; if the
backtests say no, the range definition and/or grid skeleton may be wrong.

Changes vs earlier tests:
  - range is per-coin ADAPTIVE (no BTC absolute thresholds): a session is a
    "range" when its own 3d/5d range/close is below the coin's OWN quantile AND
    its session ER is below the coin's own quantile (ex-post diagnostic)
  - grid variants: base (10 levels, width 2-6%, disaster 6%) and thin
    (16 levels, width 3-10%, disaster 8%), session lengths 3 and 5 days

Usage:
  python scripts/backtest_session_length_v3.py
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
SESSION_DAYS = (3, 5)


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


def run_sessions(symbol: str, n_days: int, n_levels: int = 10,
                 w_lo: float = 0.02, w_hi: float = 0.06,
                 disaster: float = 0.06) -> pd.DataFrame:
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
        width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, w_lo, w_hi))
        res = run_neutral_lockdown(
            to_arrays(sub), CAP, n_levels, width, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
            lock_levels=6, disaster_buffer=disaster,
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
                "sess_range": sess_range,
                "sess_er": sess_er,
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


def adaptive_mask(rows: pd.DataFrame, rq: float = 0.5, eq: float = 0.5) -> np.ndarray:
    return ((rows["sess_range"] <= rows["sess_range"].quantile(rq))
            & (rows["sess_er"] <= rows["sess_er"].quantile(eq))).to_numpy()


def report(sym: str, n: int, label: str, rows: pd.DataFrame, dep: np.ndarray) -> None:
    ret = np.where(dep, rows["ret"].to_numpy(), 0.0)
    eq_ = np.cumprod(1 + ret)
    cum = float(eq_[-1] - 1) * 100
    peak = np.maximum.accumulate(eq_)
    dd = -float(np.min((eq_ - peak) / peak)) * 100
    years = {}
    rows = rows.copy()
    rows["year"] = rows["start"].dt.year
    for y in range(2020, 2027):
        m = rows["year"] == y
        if not m.any():
            continue
        r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)[m]
        years[y] = round(float((1 + r).prod() - 1) * 100, 2)
    print(f"  {sym} {n}天 {label}: 自适应区间累计 {cum:+.2f}% | DD {dd:.2f}% "
          f"| 部署{int(dep.sum())} | 逐年{years}", flush=True)


def main() -> None:
    t0 = time.time()
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        print(f"\n=== {sym}：自适应区间定义（各币自己的分位）× 网格变体 ===")
        for n in SESSION_DAYS:
            rows = run_sessions(sym, n)
            dep = overlay(rows, adaptive_mask(rows))
            report(sym, n, "base(10层/宽2-6%/灾6%)", rows, dep)
        for n in SESSION_DAYS:
            rows = run_sessions(sym, n, n_levels=16, w_lo=0.03, w_hi=0.10, disaster=0.08)
            dep = overlay(rows, adaptive_mask(rows))
            report(sym, n, "thin(16层/宽3-10%/灾8%)", rows, dep)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
