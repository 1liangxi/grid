"""Unified oracle-gap audit for BTC / ETH / SOL.

This script does NOT tune the strategy.  It decomposes the return gap between
an ex-post oracle deployment and the current causal deployment:

  oracle_cum - actual_cum
      = missed_true_opportunity - polluted_false_deployments

For each coin it also reports how concentrated the missed return is.  If the
top few missed sessions dominate, the gap is likely outlier-driven rather than
a broad identification failure.

Primary definitions:
  BTC: weekly framework, oracle = prior actual week range/ER below their own
       medians, causal = B0.
  SOL: 3d framework, oracle = calm label, causal = price+funding ML.
  ETH: 3d framework, oracle = calm label, causal = cross+stable (overlay).

The audit intentionally uses the same grid returns already present in the
weekly / cached session tables.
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

from backtest_calm_ml import overlay  # noqa: E402
from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)


def cum_ret(df: pd.DataFrame, mask: np.ndarray) -> float:
    r = df.loc[mask.astype(bool), "ret"].to_numpy()
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def audit(df: pd.DataFrame, dep_actual: np.ndarray, dep_oracle: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    dep_actual = dep_actual.astype(bool)
    dep_oracle = dep_oracle.astype(bool)
    hit = m & dep_actual & dep_oracle
    miss = m & dep_oracle & ~dep_actual
    poll = m & dep_actual & ~dep_oracle
    n_oracle = int((m & dep_oracle).sum())
    n_actual = int((m & dep_actual).sum())
    n_hit = int(hit.sum())
    n_miss = int(miss.sum())
    n_poll = int(poll.sum())
    coverage = n_hit / n_oracle * 100 if n_oracle else 0.0
    precision = n_hit / n_actual * 100 if n_actual else 0.0

    o = cum_ret(df, m & dep_oracle)
    a = cum_ret(df, m & dep_actual)
    h = cum_ret(df, hit)
    miss_cum = cum_ret(df, miss)
    poll_cum = cum_ret(df, poll)

    print(f"\n=== {label} ===")
    print(f"  oracle: {o:+.2f}% ({n_oracle} sessions)")
    print(f"  actual: {a:+.2f}% ({n_actual} sessions)")
    print(f"  gap: {o-a:+.2f}pp")
    print(f"  overlap: {n_hit} sessions, coverage={coverage:.0f}%, precision={precision:.0f}%")
    print(f"  missed true sessions: {n_miss}, missed return={miss_cum:+.2f}%")
    print(f"  polluted sessions:    {n_poll}, pollution return={poll_cum:+.2f}%")

    miss_rows = df.loc[miss].sort_values("ret", ascending=False)
    if miss_rows.empty:
        return
    print(f"  missed-return concentration:")
    for k in (1, 3, 5, 10):
        if k > len(miss_rows):
            continue
        head = miss_rows.head(k)
        share = ((1 + head["ret"]).prod() - 1) / max(miss_cum / 100, 1e-9) * 100
        top_cum = ((1 + head["ret"]).prod() - 1) * 100
        print(
            f"    top {k:2d}: {top_cum:+6.2f}% "
            f"({share:4.0f}% of missed return)"
        )
    print(
        f"  positive missed sessions: {int((miss_rows['ret']>0).sum())}/{len(miss_rows)} "
        f"(avg {miss_rows['ret'].mean()*100:+.2f}%)"
    )


def btc_audit() -> None:
    t0 = time.time()
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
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
    w = w.dropna(subset=["ar"]).reset_index(drop=True)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    pw = []
    for ws in w["week_start"]:
        lo = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            pw.append(np.nan)
        else:
            lr_ = sub["lr"]
            pw.append(float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0)
    w["pw_er"] = pw
    true = (w["ar"] <= w["ar"].median()) & (w["ae"] <= w["ae"].median())
    dep_o = wk_overlay(w, true.to_numpy())
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep_c = wk_overlay(w, b0.to_numpy())
    audit(w, dep_c, dep_o, "BTC weekly B0")
    print(f"  (btc audit built in {time.time()-t0:.0f}s)", flush=True)


def three_day_audit(sym: str) -> None:
    t0 = time.time()
    df = load_cached(sym)
    if sym == "SOLUSDT":
        dep_actual, df2 = sol_ml_deploy(df)
        dep_actual = overlay(df2, dep_actual)
    else:
        raw, df2 = eth_cross_deploy(df)
        dep_actual = overlay(df2, raw)
    true = (df2["calm"] == 1).to_numpy()
    dep_o = overlay(df2, true)
    audit(df2, dep_actual, dep_o, f"{sym} 3d causal")
    print(f"  ({sym} audit built in {time.time()-t0:.0f}s)", flush=True)


def main() -> None:
    t0 = time.time()
    print("=== Unified oracle-gap audit ===", flush=True)
    btc_audit()
    three_day_audit("SOLUSDT")
    three_day_audit("ETHUSDT")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
