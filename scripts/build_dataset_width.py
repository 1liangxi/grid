"""Rebuild 3-day session datasets with an adaptive width cap (per-coin).

The default build_dataset clips grid width to [2%,6%] -- tuned for BTC, where
calm-session median rng72 is ~5.6%.  ETH/SOL calm medians are 7.6%/11.2%, so
the 6% cap starves their grids.  Rebuild with width_hi in {8%,10%,12%}.

Usage:
  python scripts/build_dataset_width.py --symbol SOLUSDT --width-hi 0.10
"""

from __future__ import annotations

import argparse
import os
import pickle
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
GRID_START = pd.Timestamp("2020-09-20 00:00", tz="Asia/Shanghai")
CACHE = os.path.join(ROOT, "output", "dataset_cache")


def load_1m(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(symbol,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert("Asia/Shanghai")
    return df.sort_values("ts_utc").reset_index(drop=True)


def build(symbol: str, width_hi: float, n_levels: int = 10, session_days: int = 3,
          disaster: float = 0.06) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    c, h, l = d["close"], d["high"], d["low"]
    tr = pd.Series(np.maximum(h - l, np.maximum((h - c.shift(1)).abs(), (l - c.shift(1)).abs())),
                   index=d.index)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    up = h.diff(); dn = -l.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    dx_ = 100 * (plus.ewm(alpha=1 / 14, adjust=False).mean()
                 - minus.ewm(alpha=1 / 14, adjust=False).mean()).abs() / (
        (plus.ewm(alpha=1 / 14, adjust=False).mean()
         + minus.ewm(alpha=1 / 14, adjust=False).mean()).replace(0, np.nan))
    d["adx"] = dx_.ewm(alpha=1 / 14, adjust=False).mean()
    d["lr"] = np.log(c / c.shift(1))
    rows = []
    cur = GRID_START
    end = df1m["ts_cn"].max()
    while cur + timedelta(days=session_days) <= end:
        sub = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < cur + timedelta(days=session_days))]
        if len(sub) < 500:
            cur += timedelta(days=3)
            continue
        rng72 = float(f["rng72"].asof(cur.tz_convert("UTC") - timedelta(hours=1)))
        width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, 0.02, width_hi))
        res = run_neutral_lockdown(
            to_arrays(sub), CAP, n_levels, width, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
            lock_levels=6, disaster_buffer=disaster,
        )
        dsub = sub.set_index("ts_utc").resample("1D").agg(
            {"high": "max", "low": "min", "close": "last"}).dropna()
        sess_range = (float(dsub["high"].max()) - float(dsub["low"].min())) / float(
            sub["close"].iloc[-1])
        lr_ = np.log(dsub["close"] / dsub["close"].shift(1)).dropna()
        sess_er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        before = d[d.index < cur.tz_convert("UTC")]

        def er_window(n):
            if len(before) < n + 1:
                return np.nan
            cl = before["close"].iloc[-(n + 1):].to_numpy()
            diffs = np.abs(np.diff(cl))
            return float(abs(cl[-1] - cl[0]) / diffs.sum()) if diffs.sum() > 0 else 0.0
        er3 = er_window(3)
        er5 = er_window(5)
        er10 = er_window(10)
        atr_c = float(before["atr"].iloc[-1] / before["close"].iloc[-1]) if len(before) else np.nan
        rng5 = (float(before["high"].iloc[-5:].max()) - float(before["low"].iloc[-5:].min())) \
            / float(before["close"].iloc[-1]) if len(before) >= 5 else np.nan
        rng10 = (float(before["high"].iloc[-10:].max()) - float(before["low"].iloc[-10:].min())) \
            / float(before["close"].iloc[-1]) if len(before) >= 10 else np.nan
        hh10 = float(before["high"].rolling(10).max().iloc[-1]) if len(before) >= 10 else np.nan
        ll10 = float(before["low"].rolling(10).min().iloc[-1]) if len(before) >= 10 else np.nan
        pos10 = (float(before["close"].iloc[-1]) - ll10) / (hh10 - ll10) if hh10 and hh10 > ll10 else np.nan
        ret5 = abs(float(before["close"].iloc[-1] / before["close"].iloc[-6] - 1)) if len(before) >= 6 else np.nan
        ret10 = abs(float(before["close"].iloc[-1] / before["close"].iloc[-11] - 1)) if len(before) >= 11 else np.nan
        vol20 = float(before["lr"].iloc[-20:].std()) if len(before) >= 20 else np.nan
        adx = float(before["adx"].iloc[-1]) if len(before) else np.nan
        rows.append({
            "start": cur, "ret": res["net_pnl_pct"] / 100.0,
            "close": float(sub["close"].iloc[-1]), "stopped": bool(res["stopped"]),
            "sess_rng": sess_range, "sess_er": sess_er,
            "rng72": rng72, "width": width, "atr_c": atr_c,
            "er3": er3, "er5": er5, "er10": er10,
            "rng5": rng5, "rng10": rng10, "adx": adx, "pos10": pos10,
            "ret5": ret5, "ret10": ret10, "vol20": vol20,
        })
        cur += timedelta(days=session_days)
    df = pd.DataFrame(rows)
    df["p1_rng"] = df["sess_rng"].shift(1)
    df["p1_er"] = df["sess_er"].shift(1)
    df["p2_rng"] = df["sess_rng"].shift(2)
    df["p2_er"] = df["sess_er"].shift(2)
    rq, eq = df["sess_rng"].median(), df["sess_er"].median()
    df["calm"] = ((df["sess_rng"] <= rq) & (df["sess_er"] <= eq)).astype(int)
    df["year"] = df["start"].dt.year
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--width-hi", type=float, required=True)
    ap.add_argument("--levels", type=int, default=10)
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--disaster", type=float, default=0.06)
    args = ap.parse_args()
    t0 = time.time()
    df = build(args.symbol, args.width_hi, args.levels, args.days, args.disaster)
    path = os.path.join(CACHE, f"{args.symbol}_w{int(args.width_hi*100)}_l{args.levels}_d{args.days}_db{int(args.disaster*100)}.pkl")
    with open(path, "wb") as f:
        pickle.dump(df, f)
    calm = df[df["calm"] == 1]
    cum = float((1 + calm["ret"]).prod() - 1) * 100
    print(f"{args.symbol} width_hi={args.width_hi} levels={args.levels} days={args.days}: "
          f"sessions={len(df)} "
          f"calm={len(calm)} calm_cum={cum:+.2f}% avg={calm['ret'].mean()*100:+.3f}% "
          f"({time.time()-t0:.0f}s) -> {path}")


if __name__ == "__main__":
    main()
