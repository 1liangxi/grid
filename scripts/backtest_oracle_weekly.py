"""Step 2: oracle -- apply the grid to all range weeks (unified definition).

Range state per day: 7d ER<0.30 & 7d high-low range in [2%,8%] (from
range_time_stats).  A week is "range" if >=4 of its 7 days are range days.
Oracle = deploy every range week (grid returns from the weekly table).
Compare to the causal detectors (BTC B0 / ETH B0 / SOL B0).

Usage:
  python scripts/backtest_oracle_weekly.py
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
    results = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        print(f"loading {sym} 1m ...", flush=True)
        df1m = load_btc_1m() if sym == "BTCUSDT" else load_1m(sym, START_2020)
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        f = build_features(h1)
        h1_cn = h1.copy()
        h1_cn.index = h1_cn.index.tz_convert("Asia/Shanghai")
        d_days = range_days(h1_cn).dropna(subset=["er7"])
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10,
                            capital=CAP, feature_shift_hours=1)
        dd = df1m.set_index("ts_utc").resample("1D").last().dropna()
        dd["lr"] = np.log(dd["close"] / dd["close"].shift(1))
        w["pw_er"] = [prior_week_er(dd, ws) for ws in w["week_start"]]
        # week is range if >=4/7 days are range days
        w["range_days"] = [
            int(d_days.loc[(d_days.index >= ws) & (d_days.index < ws + timedelta(days=7)),
                           "is_range"].sum())
            for ws in w["week_start"]]
        oracle = w["range_days"] >= 4
        dep_o = overlay(w, oracle.to_numpy())
        b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
        dep_b = overlay(w, b0.to_numpy())
        print(f"  {sym}: weeks={len(w)} oracle={int(dep_o.sum())} B0={int(dep_b.sum())} "
              f"({time.time()-t0:.0f}s)", flush=True)
        o_cum, b_cum = 0.0, 0.0
        o_blind, b_blind = 1.0, 1.0
        for y in TEST_YEARS:
            o_blind *= 1 + year_ret(w, dep_o, y) / 100
            b_blind *= 1 + year_ret(w, dep_b, y) / 100
        o_cum = float((1 + w.loc[dep_o, "ret"]).prod() - 1) * 100
        b_cum = float((1 + w.loc[dep_b, "ret"]).prod() - 1) * 100
        results[sym] = (o_cum, (o_blind - 1) * 100, b_cum, (b_blind - 1) * 100)
        print(f"    oracle: full={o_cum:+.2f}% blind={(o_blind-1)*100:+.2f}% | "
              f"B0: full={b_cum:+.2f}% blind={(b_blind-1)*100:+.2f}%")
    print("\n=== summary ===")
    for sym, (o_f, o_b, b_f, b_b) in results.items():
        print(f"  {sym}: oracle blind={o_b:+.2f}%  B0 blind={b_b:+.2f}%  gap={o_b-b_b:+.2f}pp")


if __name__ == "__main__":
    main()
