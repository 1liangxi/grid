"""Weekly oracle with per-coin ADAPTIVE amplitude bands (30-70 pct of rng7).

Fixes the flaw in 12.11: the fixed [2%,8%] band was BTC-scaled and excluded
88-97% of ETH/SOL days.  Adaptive bands give all three coins ~40% range time.
Week is range if >=4/7 days are range days; oracle deploys all range weeks.

Usage:
  python scripts/backtest_oracle_adaptive.py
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

from backtest_detector_replacement_wf import overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from range_time_stats import range_days  # noqa: E402
from regime_research import build_features, load_1m  # noqa: E402

CAP = 10_000.0
TEST_YEARS = (2023, 2024, 2025, 2026)
START_2020 = 1_577_836_800_000


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        print(f"loading {sym} ...", flush=True)
        df1m = load_btc_1m() if sym == "BTCUSDT" else load_1m(sym, START_2020)
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        f = build_features(h1)
        h1_cn = h1.copy()
        h1_cn.index = h1_cn.index.tz_convert("Asia/Shanghai")
        d_days = range_days(h1_cn).dropna(subset=["er7"])
        # adaptive band: rolling 120d 30-70 pct of rng7 (causal-ish for stats)
        rq30 = d_days["rng7"].rolling(120, min_periods=60).quantile(0.30)
        rq70 = d_days["rng7"].rolling(120, min_periods=60).quantile(0.70)
        d_days["is_range_a"] = (d_days["er7"] < 0.30) & (d_days["rng7"] >= rq30) & (d_days["rng7"] <= rq70)
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                            feature_shift_hours=1)
        dd = df1m.set_index("ts_utc").resample("1D").last().dropna()
        dd["lr"] = np.log(dd["close"] / dd["close"].shift(1))
        w["pw_er"] = [prior_week_er(dd, ws) for ws in w["week_start"]]
        w["range_days"] = [
            int(d_days.loc[(d_days.index >= ws) & (d_days.index < ws + timedelta(days=7)),
                           "is_range_a"].sum())
            for ws in w["week_start"]]
        oracle = w["range_days"] >= 4
        dep_o = overlay(w, oracle.to_numpy())
        o_cum = float((1 + w.loc[dep_o, "ret"]).prod() - 1) * 100
        o_blind = 1.0
        years = {}
        for y in TEST_YEARS:
            m = (w["year"] == y).to_numpy() & dep_o
            r = np.where(m, w["ret"].to_numpy(), 0.0)[m]
            o = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            o_blind *= 1 + o / 100
            years[y] = round(o, 2)
        print(f"  {sym}: oracle n={int(dep_o.sum())} ({int(dep_o.sum())/len(w)*100:.0f}% weeks) "
              f"full={o_cum:+.2f}% blind={(o_blind-1)*100:+.2f}% years={years} "
              f"({time.time()-t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
