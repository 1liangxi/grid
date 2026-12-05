"""SOL: re-anchor grid (drift-following) on all sessions and ML deployments."""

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
from grid_engine_variants import to_arrays  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402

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
    sol = load_cached("SOLUSDT").sort_values("start").reset_index(drop=True)
    df1m = load_1m("SOLUSDT")
    print(f"data ready ({time.time()-t0:.0f}s)")

    def run_all(re_pct: float) -> np.ndarray:
        rets = np.zeros(len(sol))
        for i, r in sol.iterrows():
            sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
            if len(sub) < 500:
                continue
            rp = float(np.clip(r["rng72"], 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=re_pct, lock_levels=LOCK)
            rets[i] = res["net_pnl_pct"] / 100.0
        return rets

    # all-sessions
    print("=== all sessions (no entry prediction) ===")
    for re_pct in (0.01, 0.02, 0.03):
        rets = run_all(re_pct)
        m = np.isin(sol["year"].to_numpy(), TEST_YEARS)
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        print(f"  reanchor={re_pct*100:.0f}%: blind={cum:+7.2f}%", flush=True)

    # ML entry + reanchor execution
    btc = load_cached("BTCUSDT")
    idx = set(sol["start"]).intersection(btc["start"])
    sol2 = sol[sol["start"].isin(idx)].reset_index(drop=True)
    btc2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
    sol2["btc_rng72"] = btc2["rng72"]
    sol2["btc_er5"] = btc2["er5"]
    sol2["btc_fnd_last"] = btc2["fnd_last"]
    sol2["btc_fnd7"] = btc2["fnd7_mean"]
    sol2["btc_fnd30"] = btc2["fnd30_mean"]
    feats = FEATURES + FUND_ALL
    dep_all = np.zeros(len(sol2), dtype=bool)
    for ty in TEST_YEARS:
        tr = sol2[sol2["year"] < ty]
        te = sol2[sol2["year"] == ty]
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
        dep_all[np.flatnonzero((sol2["year"] == ty).to_numpy())[p >= best_thr]] = True
    dep = overlay(sol2, dep_all)
    dep_idx = sol2.index[dep]
    print(f"\n=== ML entry ({len(dep_idx)} sessions) + reanchor execution ===")
    for re_pct in (0.01, 0.02, 0.03):
        rets = sol2["ret"].to_numpy().copy()
        for i in dep_idx:
            r = sol2.loc[i]
            sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
            if len(sub) < 500:
                continue
            rp = float(np.clip(r["rng72"], 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=re_pct, lock_levels=LOCK)
            rets[i] = res["net_pnl_pct"] / 100.0
        m = np.isin(sol2["year"].to_numpy(), TEST_YEARS) & dep
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (sol2["year"] == ty).to_numpy() & dep
            rr = rets[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        print(f"  reanchor={re_pct*100:.0f}%: blind={cum:+7.2f}% years={by}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
