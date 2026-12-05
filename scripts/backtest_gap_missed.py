"""Which true range weeks does B0 miss, and what do they look like?"""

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


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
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

    true_rng = (w["actual_rng"] >= 0.02) & (w["actual_rng"] <= 0.08) & (w["actual_er"] < 0.5)
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep = overlay(w, b0.to_numpy())
    miss = (~dep) & true_rng.to_numpy()
    hit = dep & true_rng.to_numpy()
    m, h = w[miss], w[hit]
    print(f"missed true weeks: {len(m)}  caught: {len(h)}  ({time.time()-t0:.0f}s)")
    cols = ["week_start", "rng72", "pw_er", "er24", "actual_rng", "actual_er", "ret"]
    pd.set_option("display.width", 200)
    print("\n--- missed weeks ---")
    print(m[cols].sort_values("ret").to_string(index=False))
    print("\n--- missed by reason ---")
    rng_lo = (m["rng72"] < 0.03)
    rng_hi = (m["rng72"] > 0.06)
    er_hi = (m["pw_er"] >= 0.45)
    print(f"  rng72<0.03: {int(rng_lo.sum())}  rng72>0.06: {int(rng_hi.sum())}  "
          f"pw_er>=0.45: {int(er_hi.sum())}")
    print(f"  rng72<0.03 avg ret: {m.loc[rng_lo,'ret'].mean()*100:+.2f}%  "
          f"rng72>0.06 avg ret: {m.loc[rng_hi,'ret'].mean()*100:+.2f}%  "
          f"er_hi avg ret: {m.loc[er_hi,'ret'].mean()*100:+.2f}%")
    print("\n--- caught weeks ---")
    print(h[cols].sort_values("ret").to_string(index=False))


if __name__ == "__main__":
    main()
