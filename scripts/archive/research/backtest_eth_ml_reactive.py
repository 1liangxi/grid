"""ETH: ML entry + reactive (breakout-freeze) execution.

ML selects candidate sessions (imprecise, includes false calms); the reactive
grid freezes on breakouts so false-calm trend losses are capped while true
calms keep oscillating.  Combination never tested before.

Usage:
  python scripts/backtest_eth_ml_reactive.py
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
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from grid_reactive import run_reactive_grid  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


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


def main() -> None:
    t0 = time.time()
    eth = load_cached("ETHUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(eth["start"]).intersection(btc["start"])
    eth = eth[eth["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    eth["btc_rng72"] = btc["rng72"]
    eth["btc_er5"] = btc["er5"]
    eth["btc_fnd_last"] = btc["fnd_last"]
    eth["btc_fnd7"] = btc["fnd7_mean"]
    eth["btc_fnd30"] = btc["fnd30_mean"]
    feats = FEATURES + FUND_ALL

    # ML entry (train-selected threshold per year)
    dep_all = np.zeros(len(eth), dtype=bool)
    for ty in TEST_YEARS:
        tr = eth[eth["year"] < ty]
        te = eth[eth["year"] == ty]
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
        dep_all[np.flatnonzero((eth["year"] == ty).to_numpy())[p >= best_thr]] = True
    dep = overlay(eth, dep_all)
    dep_idx = eth.index[dep]
    print(f"ML deployed sessions: {len(dep_idx)} ({time.time()-t0:.0f}s)")

    df1m = load_1m("ETHUSDT")
    print("re-simulating with reactive execution ...", flush=True)
    for brk, res in ((0.02, 0.005), (0.02, 0.01), (0.03, 0.01)):
        rets = eth["ret"].to_numpy().copy()
        for i in dep_idx:
            r = eth.loc[i]
            sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
            if len(sub) < 500:
                rets[i] = 0.0
                continue
            rp = float(np.clip(r["rng72"], 0.02, 0.06))
            res_ = run_reactive_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                     FUNDING, skip_band=0.25, funding_mode="both_pay",
                                     break_pct=brk, resume_pct=res, lock_levels=LOCK)
            rets[i] = res_["net_pnl_pct"] / 100.0
        m = np.isin(eth["year"].to_numpy(), TEST_YEARS) & dep
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (eth["year"] == ty).to_numpy() & dep
            rr = rets[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        print(f"  break={brk*100:.0f}% resume={res*100:.1f}%: blind={cum:+7.2f}% "
              f"years={by}", flush=True)
    # reference: fixed-grid ML execution
    m = np.isin(eth["year"].to_numpy(), TEST_YEARS) & dep
    r = eth["ret"].to_numpy()[m]
    print(f"  fixed-grid ML: blind={float((1+r).prod()-1)*100:+.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
