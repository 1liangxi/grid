"""Test the 7-day volatility window (rng168) vs the 72h window (rng72).

Prediction target is the NEXT 7 days; rng72 (72h) may be a poor proxy while
rng168 (prior full week) aligns the lookback window with the forecast window.
Checks correlation with ex-post weekly range and walk-forward blind tests.

Usage:
  python scripts/backtest_rng168.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_detector_replacement_wf import overlay, year_ret  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
TEST_YEARS = (2023, 2024, 2025, 2026)


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
    print(f"weeks: {len(w)} ({time.time()-t0:.0f}s)", flush=True)

    # rng168: prior 168h (Mon 00:00 - 168h .. Mon 00:00) high-low / close
    # strictly causal: only data before week start
    rng168 = []
    rng24 = []
    for ws in w["week_start"]:
        ws_utc = ws.tz_convert("UTC")
        sub = df1m[(df1m["ts_utc"] >= ws_utc - timedelta(hours=168)) &
                   (df1m["ts_utc"] < ws_utc)]
        if len(sub) < 1000:
            rng168.append(np.nan)
            rng24.append(np.nan)
            continue
        base = sub["close"].iloc[-1]
        rng168.append(float((sub["high"].max() - sub["low"].min()) / base))
        sub24 = sub[sub["ts_utc"] >= ws_utc - timedelta(hours=24)]
        rng24.append(float((sub24["high"].max() - sub24["low"].min()) / base))
    w["rng168"] = rng168
    w["rng24"] = rng24

    # ex-post actual weekly range
    rows = []
    for ws in w["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            rows.append(np.nan)
            continue
        rows.append((sub["high"].max() - sub["low"].min()) / sub["close"].iloc[0])
    w["actual_rng"] = rows

    print("\n=== correlation with ex-post weekly range ===")
    for c in ("rng72", "rng168", "rng24"):
        corr = w[[c, "actual_rng"]].corr().iloc[0, 1]
        print(f"  {c:8s}: corr={corr:.3f}")

    cands = {
        "B0_72h": (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45),
        "B7_168[3-6]": (w["rng168"] >= 0.03) & (w["rng168"] <= 0.06) & (w["pw_er"] < 0.45),
        "B7_168[2-6]": (w["rng168"] >= 0.02) & (w["rng168"] <= 0.06) & (w["pw_er"] < 0.45),
        "B7_168[2-8]": (w["rng168"] >= 0.02) & (w["rng168"] <= 0.08) & (w["pw_er"] < 0.45),
        "B7_168[3-6]_noER": (w["rng168"] >= 0.03) & (w["rng168"] <= 0.06),
        "B7_168&rng24": (w["rng168"] >= 0.03) & (w["rng168"] <= 0.06) &
                        (w["rng24"] >= 0.005) & (w["rng24"] <= 0.03) & (w["pw_er"] < 0.45),
    }
    print("\n=== full-sample & blind per candidate ===")
    results = {}
    for name, raw in cands.items():
        dep = overlay(w, raw.to_numpy())
        cum = float((1 + w.loc[dep, "ret"]).prod() - 1) * 100
        blind = 1.0
        years = {}
        for y in TEST_YEARS:
            o = year_ret(w, dep, y)
            blind *= 1 + o / 100
            years[y] = round(o, 2)
        results[name] = (w, dep)
        print(f"  {name:15s}: full={cum:+7.2f}% blind={(blind-1)*100:+7.2f}% "
              f"deployed={int(dep.sum()):3d} years={years}")

    print("\n=== walk-forward (select best on prior 3y, blind) ===")
    oos = 1.0
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best, best_c = None, -10**9
        for name, (tbl, dep) in results.items():
            tm = np.isin(tbl["year"].to_numpy(), train)
            r = np.where(tm & dep, tbl["ret"].to_numpy(), 0.0)[tm]
            c = float((1 + r).prod() - 1) * 100
            if c > best_c:
                best_c, best = c, name
        tbl, dep = results[best]
        o = year_ret(tbl, dep, ty)
        oos *= 1 + o / 100
        print(f"  test {ty}: chose {best} (train {best_c:+.2f}%) -> blind {o:+.2f}%")
    print(f"\nwalk-forward compound: {(oos-1)*100:+.2f}%")


if __name__ == "__main__":
    main()
