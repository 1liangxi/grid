"""Anatomize the oracle gap: how concentrated is the missed +78%?
If a handful of weeks drive it, they are likely unpredictable outliers."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_detector_replacement_wf import overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402


def main() -> None:
    t0 = time.time()
    df1m = load_btc_1m()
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
    w["actual_rng"], w["actual_er"] = zip(*rows)
    print(f"table built ({time.time()-t0:.0f}s)", flush=True)

    true_rng = (w["actual_rng"] >= 0.02) & (w["actual_rng"] <= 0.08) & (w["actual_er"] < 0.5)
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06)
    dep = overlay(w, b0.to_numpy())
    miss = (~dep) & true_rng.to_numpy()
    m = w[miss].sort_values("ret", ascending=False)
    tot = float((1 + m["ret"]).prod() - 1) * 100
    print(f"\nmissed true-range weeks: {len(m)}  total: {tot:+.2f}%")
    cum = 1.0
    print("top 15 by ret, cumulative contribution:")
    for i, (_, r) in enumerate(m.head(15).iterrows()):
        cum *= 1 + r["ret"]
        print(f"  {i+1:2d}. {r['week_start'].strftime('%Y-%m-%d')} "
              f"ret={r['ret']*100:+.2f}%  cum={(cum-1)*100:+.2f}%")
    for k in (3, 5, 10):
        share = ((1 + m.head(k)["ret"]).prod() - 1) * 100 / tot * 100
        print(f"top {k} weeks share of total: {share:.0f}%")
    # how many missed weeks are positive?
    print(f"positive missed weeks: {(m['ret']>0).sum()} / {len(m)}")
    print(f"missed weeks avg ret: {m['ret'].mean()*100:+.3f}%")


if __name__ == "__main__":
    main()
