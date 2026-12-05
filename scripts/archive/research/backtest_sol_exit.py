"""SOL exit optimization: early exit on false-calm breakout.

Keep SOL price+funding ML entry unchanged; add an early exit when price moves
beyond +/- exit_buffer from session start (the 'false-calm breakout' pattern
that caused the 2024 -12.4%).  Pre-registered buffers {1.5%, 2%, 2.5%, 3%}.

Usage:
  python scripts/backtest_sol_exit.py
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

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES, TEST_YEARS, THRESHOLDS,
    add_funding_features, load_funding_series,
)
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
DISASTER = 0.06
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
CN_TZ = "Asia/Shanghai"


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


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


def run_session(df1m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp,
                rp: float, exit_buffer: float) -> dict:
    sub = df1m[(df1m["ts_cn"] >= start) & (df1m["ts_cn"] < end)]
    if len(sub) < 500:
        return {"ret": 0.0, "stopped": False}
    if exit_buffer > 0:
        c = sub["close"].to_numpy()
        sp = c[0]
        hit = np.flatnonzero((c < sp * (1 - exit_buffer)) | (c > sp * (1 + exit_buffer)))
        if len(hit):
            t = hit[0]
            if t > 0:
                sub = sub.iloc[: t + 1]
    res = run_neutral_lockdown(
        to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
        stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
        lock_levels=LOCK, disaster_buffer=DISASTER,
    )
    return {"ret": res["net_pnl_pct"] / 100.0, "stopped": bool(res["stopped"])}


def main() -> None:
    t0 = time.time()
    sol = load_cached("SOLUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(sol["start"]).intersection(btc["start"])
    sol = sol[sol["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    sol["btc_rng72"] = btc["rng72"]
    sol["btc_er5"] = btc["er5"]
    sol["btc_fnd_last"] = btc["fnd_last"]
    sol["btc_fnd7"] = btc["fnd7_mean"]
    sol["btc_fnd30"] = btc["fnd30_mean"]
    feats = FEATURES + FUND_ALL

    # reproduce deployments
    dep_all = np.zeros(len(sol), dtype=bool)
    for ty in TEST_YEARS:
        tr = sol[sol["year"] < ty]
        te = sol[sol["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = None, -10**9
        for thr in THRESHOLDS:
            p_tr = mdl.predict_proba(Xtr)[:, 1]
            d = overlay(tr, p_tr >= thr)
            c = period_cum(tr, d, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        dep_all[np.flatnonzero((sol["year"] == ty).to_numpy())[p >= best_thr]] = True
    dep = overlay(sol, dep_all)
    dep_idx = sol.index[dep]
    print(f"deployed sessions: {len(dep_idx)} ({time.time()-t0:.0f}s)")

    df1m = load_1m("SOLUSDT")
    print("re-simulating deployed sessions with exit buffers ...", flush=True)
    results = {}
    for buf in (0.0, 0.015, 0.02, 0.025, 0.03):
        rets = sol["ret"].to_numpy().copy()
        stopped = sol["stopped"].to_numpy().copy()
        n_exit = 0
        for i in dep_idx:
            r = sol.loc[i]
            s = r["start"]
            rp = float(np.clip(r["rng72"], 0.02, 0.06))
            res = run_session(df1m, s, s + timedelta(days=3), rp, buf)
            rets[i] = res["ret"]
            stopped[i] = res["stopped"]
            if buf > 0:
                # detect whether truncation happened (re-run cheap check)
                sub = df1m[(df1m["ts_cn"] >= s) & (df1m["ts_cn"] < s + timedelta(days=3))]
                c = sub["close"].to_numpy()
                sp = c[0]
                if np.any((c < sp * (1 - buf)) | (c > sp * (1 + buf))):
                    n_exit += 1
        m = np.isin(sol["year"].to_numpy(), TEST_YEARS) & dep
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (sol["year"] == ty).to_numpy() & dep
            rr = rets[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        results[buf] = (cum, by, n_exit)
        print(f"  exit={buf*100:4.1f}%: blind={cum:+7.2f}% years={by} "
              f"triggered={n_exit}/{len(dep_idx)}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
