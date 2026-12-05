"""TRX weekly return-structure diagnosis."""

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

from backtest_fleet_ab import build_our_weeks  # noqa: E402
from regime_research import build_features  # noqa: E402


def main() -> None:
    t0 = time.time()
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df1m = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='TRXUSDT' AND timeframe='1m' "
        "AND ts_utc >= 1577836800000 ORDER BY ts_utc", conn)
    conn.close()
    df1m["ts_utc"] = pd.to_datetime(df1m["ts_utc"], unit="ms", utc=True)
    df1m["ts_cn"] = df1m["ts_utc"].dt.tz_convert("Asia/Shanghai")
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
    rows = []
    for ws in w["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            rows.append((np.nan, np.nan))
            continue
        o = sub["close"].iloc[0]
        rng = (sub["high"].max() - sub["low"].min()) / o
        lr_ = np.log(sub["close"] / sub["close"].shift(1)).dropna()
        er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        rows.append((rng, er))
    w["ar"], w["ae"] = zip(*rows)
    w = w.dropna(subset=["ar"])
    calm_mask = (w["ar"] <= w["ar"].median()) & (w["ae"] <= w["ae"].median())
    calm, trend = w[calm_mask], w[~calm_mask]
    print(f"=== TRX weekly ({time.time()-t0:.0f}s) ===")
    print(f"calm weeks: {len(calm)} avg={calm['ret'].mean()*100:+.3f}% "
          f"win={(calm['ret']>0).mean()*100:.0f}% stopped={(calm['stopped'].mean()*100):.0f}%")
    print(f"trend weeks: {len(trend)} avg={trend['ret'].mean()*100:+.3f}% "
          f"win={(trend['ret']>0).mean()*100:.0f}% stopped={(trend['stopped'].mean()*100):.0f}%")
    print(f"all avg={w['ret'].mean()*100:+.3f}% worst={w['ret'].min()*100:.2f}%")
    print(f"rng72 med={w['rng72'].median():.3f} actual_rng med={w['ar'].median():.3f}")
    # adaptive-percentile detection + walk-forward blind
    from backtest_detector_replacement_wf import overlay, year_ret
    TEST_YEARS = (2023, 2024, 2025, 2026)
    roll_lo = w["rng72"].rolling(52, min_periods=20).quantile(0.25).shift(1)
    roll_hi = w["rng72"].rolling(52, min_periods=20).quantile(0.60).shift(1)
    # need pw_er: compute from daily
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    pw = []
    for ws in w["week_start"]:
        lo_ = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo_) & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            pw.append(np.nan)
            continue
        lr_ = sub["lr"]
        pw.append(float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0)
    w["pw_er"] = pw
    for er_thr in (0.45, 0.55, 0.65):
        det = (w["rng72"] >= roll_lo) & (w["rng72"] <= roll_hi) & (w["pw_er"] < er_thr)
        dep = overlay(w, det.to_numpy())
        blind = 1.0
        by = {}
        for y in TEST_YEARS:
            o = year_ret(w, dep, y)
            blind *= 1 + o / 100
            by[y] = round(o, 2)
        full = float((1 + w.loc[dep, "ret"]).prod() - 1) * 100
        print(f"adaptive rng25-60 + pw_er<{er_thr}: full={full:+7.2f}% "
              f"blind={(blind-1)*100:+7.2f}% deployed={int(dep.sum())} years={by}")
    # calm-week oracle
    calm_mask = (w["ar"] <= w["ar"].median()) & (w["ae"] <= w["ae"].median())
    dep = overlay(w, calm_mask.to_numpy())
    blind = 1.0
    for y in TEST_YEARS:
        blind *= 1 + year_ret(w, dep, y) / 100
    print(f"calm oracle: blind={(blind-1)*100:+7.2f}% deployed={int(dep.sum())}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
