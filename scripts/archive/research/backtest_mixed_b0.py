"""Mixed exec v3: keep each coin's SETTLED range detector; re-anchor only on
weeks/sessions NOT identified as range.

BTC: B0 (rng72 band + pw_er) -> fixed grid on identified weeks; re-anchor on
the rest.  ETH: cross+stable -> fixed grid on identified; re-anchor on rest.
SOL: ML -> fixed grid on identified; re-anchor on rest (reference +183.8%).

Usage:
  python scripts/backtest_mixed_b0.py
"""

from __future__ import annotations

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
from grid_engine_variants import to_arrays  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402
from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from backtest_range_features import range_semantic_features, load_1h  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"
TEST_YEARS = (2023, 2024, 2025, 2026)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def btc_weekly():
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1)
    pw = []
    for ws in w["week_start"]:
        lo_ = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert(CN_TZ) >= lo_) & (d.index.tz_convert(CN_TZ) < ws)]
        if len(sub) < 5:
            pw.append(np.nan)
            continue
        lr_ = sub["lr"]
        pw.append(float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0)
    w["pw_er"] = pw
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    return w, b0, df1m


def eth_cross():
    df = load_cached("ETHUSDT").sort_values("start").reset_index(drop=True)
    h = load_1h("ETHUSDT")
    sem = range_semantic_features(df, h)
    df = pd.concat([df, sem], axis=1)
    for c in ("n_cross", "ch_slope"):
        df[f"{c}_q"] = df[c].rolling(52, min_periods=20).rank(pct=True).shift(1)
    mask = ((df["n_cross_q"] >= 0.6) & (df["ch_slope_q"] <= 0.4)).to_numpy()
    return df, mask


def main() -> None:
    t0 = time.time()
    # ---- BTC ----
    print("=== BTC: B0 identified fixed, rest re-anchor ===")
    w, b0, df1m = btc_weekly()
    for re_pct in (0.02, 0.025, 0.03, 0.04):
        rets = w["ret"].to_numpy().copy()
        unid = ~b0.to_numpy()
        freq = []
        for i in np.flatnonzero(unid):
            ws = w["week_start"].iloc[i]
            sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
            if len(sub) < 1000:
                continue
            rp = float(np.clip(w["rng72"].iloc[i], 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=re_pct, lock_levels=LOCK)
            rets[i] = res["net_pnl_pct"] / 100.0
            freq.append(res.get("n_reanchor", 0))
        m = np.isin(w["year"].to_numpy(), TEST_YEARS)
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (w["year"] == ty).to_numpy()
            rr = rets[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        print(f"  reanchor={re_pct*100:.1f}%: blind={cum:+7.2f}% years={by} "
              f"unid={int(unid.sum())} avg_re={np.mean(freq):.1f}/wk", flush=True)

    # ---- ETH ----
    print("\n=== ETH: cross+stable identified fixed, rest re-anchor ===")
    df, mask = eth_cross()
    df1m = load_1m("ETHUSDT")
    for re_pct in (0.015, 0.0175, 0.02, 0.0225, 0.025, 0.03):
        rets = df["ret"].to_numpy().copy()
        unid = ~mask
        freq, fees_all = [], []
        for i in np.flatnonzero(unid):
            r = df.iloc[i]
            sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
            if len(sub) < 500:
                continue
            rp = float(np.clip(r["rng72"], 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=re_pct, lock_levels=LOCK)
            rets[i] = res["net_pnl_pct"] / 100.0
            freq.append(res.get("n_reanchor", 0))
            fees_all.append(res["fees"])
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (df["year"] == ty).to_numpy()
            rr = rets[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        print(f"  reanchor={re_pct*100:.1f}%: blind={cum:+7.2f}% years={by} "
              f"unid={int(unid.sum())} avg_re={np.mean(freq):.1f}/sess "
              f"max_re={max(freq)} fees=${sum(fees_all):,.0f}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
