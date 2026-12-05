"""Estimate how much calendar time the three candidates have grid orders active."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy  # noqa: E402
from regime_research import build_features  # noqa: E402

TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
NEW_TOP = ["dvol_ratio", "sc_reserve", "dvol_spread"]


def union_seconds(intervals: list[tuple[int, int]]) -> int:
    if not intervals:
        return 0
    intervals = sorted(intervals)
    total = 0
    cur_start, cur_end = intervals[0]
    for s, e in intervals[1:]:
        if s <= cur_end:
            cur_end = max(cur_end, e)
        else:
            total += cur_end - cur_start
            cur_start, cur_end = s, e
    total += cur_end - cur_start
    return total


def coverage(intervals: list[tuple[int, int]], start_ms: int, end_ms: int) -> float:
    clipped = [
        (max(s, start_ms), min(e, end_ms))
        for s, e in intervals
        if e > start_ms and s < end_ms
    ]
    total = union_seconds(clipped) / 1000.0
    window = (end_ms - start_ms) / 1000.0
    return total / window * 100 if window else 0.0


def btc_intervals() -> list[tuple[int, int]]:
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000, feature_shift_hours=1)
    pw = []
    for ws in w["week_start"]:
        lo = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            pw.append(np.nan)
            continue
        lr = sub["lr"]
        pw.append(float(abs(lr.sum()) / lr.abs().sum()) if lr.abs().sum() > 0 else 0.0)
    w["pw_er"] = pw
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep = wk_overlay(w, b0.to_numpy())
    m = np.isin(w["year"].to_numpy(), TEST_YEARS)
    out = []
    for start, d in zip(w.loc[m, "week_start"], dep[m]):
        if not d:
            continue
        s = start.tz_convert("UTC").timestamp() * 1000
        out.append((int(s), int(s + 7 * 86_400_000)))
    return out


def sol_intervals() -> list[tuple[int, int]]:
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat([sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
    dep, df = fixed_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + NEW_TOP)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    out = []
    for start, d in zip(df.loc[m, "start"], dep[m]):
        if not d:
            continue
        s = start.tz_convert("UTC").timestamp() * 1000
        out.append((int(s), int(s + 3 * 86_400_000)))
    return out


def eth_intervals() -> list[tuple[int, int]]:
    btc = load_cached("BTCUSDT")
    eth = prepare("ETHUSDT", btc)
    raw, df = eth_cross_deploy(eth)
    dep = raw & (df["pos10"] <= 0.90).to_numpy()
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    out = []
    for start, d in zip(df.loc[m, "start"], dep[m]):
        if not d:
            continue
        s = start.tz_convert("UTC").timestamp() * 1000
        out.append((int(s), int(s + 3 * 86_400_000)))
    return out


def main() -> None:
    t0 = time.time()
    intervals = {
        "btc": btc_intervals(),
        "sol": sol_intervals(),
        "eth": eth_intervals(),
    }
    start_ms = int(pd.Timestamp("2023-01-01", tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp("2026-08-15", tz="UTC").timestamp() * 1000)
    all_intervals = intervals["btc"] + intervals["sol"] + intervals["eth"]
    print("per-coin full-session coverage 2023-01-01 .. 2026-08-15:", flush=True)
    for name, ints in intervals.items():
        print(f"  {name}: {coverage(ints, start_ms, end_ms):.1f}%", flush=True)
    any_cov = coverage(all_intervals, start_ms, end_ms)
    print(f"  ANY coin active: {any_cov:.1f}%", flush=True)

    # yearly breakdown
    print("\nyearly ANY-coin coverage:", flush=True)
    for y in TEST_YEARS:
        s = int(pd.Timestamp(f"{y}-01-01", tz="UTC").timestamp() * 1000)
        e = int(pd.Timestamp(f"{y+1}-01-01", tz="UTC").timestamp() * 1000) if y < 2026 else end_ms
        print(f"  {y}: {coverage(all_intervals, s, e):.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
