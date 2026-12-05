"""3-day ML calm classifier + cross-coin range & volume features (BTC).

New information sources never used at 3-day scale: prior-session ETH/SOL ranges
(cross-coin calm consensus) and BTC volume.  Strictly causal: features use the
completed PRIOR 3-day session.

Usage:
  python scripts/backtest_3d_crosscoin.py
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
    TEST_YEARS, THRESHOLDS,
    add_funding_features, load_funding_series,
)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def prior_session_rng_vol(sym: str, df: pd.DataFrame) -> pd.DataFrame:
    """Prior-session range & volume for another coin, aligned to df's sessions."""
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    rows = pd.read_sql_query(
        "SELECT ts_utc, high, low, close, volume FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    rows["ts_utc"] = pd.to_datetime(rows["ts_utc"], unit="ms", utc=True)
    rows["ts_cn"] = rows["ts_utc"].dt.tz_convert("Asia/Shanghai")
    out = {}
    for s in df["start"]:
        sub = rows[(rows["ts_cn"] >= s - timedelta(days=3)) & (rows["ts_cn"] < s)]
        if len(sub) < 500:
            out[s] = (np.nan, np.nan)
            continue
        o = sub["close"].iloc[0]
        rng = (sub["high"].max() - sub["low"].min()) / o
        out[s] = (float(rng), float(sub["volume"].mean()))
    return pd.DataFrame({"start": df["start"],
                         f"{sym[:3].lower()}_p_rng": [out.get(s, (np.nan, np.nan))[0] for s in df["start"]],
                         f"{sym[:3].lower()}_p_vol": [out.get(s, (np.nan, np.nan))[1] for s in df["start"]]})


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    eth = load_cached("ETHUSDT")
    sol = load_cached("SOLUSDT")
    print(f"datasets loaded ({time.time()-t0:.0f}s)", flush=True)

    idx = set(btc["start"]).intersection(eth["start"]).intersection(sol["start"])
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    eth = eth[eth["start"].isin(idx)].reset_index(drop=True)
    sol = sol[sol["start"].isin(idx)].reset_index(drop=True)
    print(f"aligned sessions: {len(btc)}", flush=True)

    # cross-coin prior-session features (causal)
    eth_x = prior_session_rng_vol("ETHUSDT", btc)
    sol_x = prior_session_rng_vol("SOLUSDT", btc)
    btc_x = prior_session_rng_vol("BTCUSDT", btc)
    btc = btc.merge(eth_x, on="start").merge(sol_x, on="start").merge(btc_x, on="start")
    btc["btc_rng72"] = btc["rng72"]
    btc["btc_er5"] = btc["er5"]

    # BTC's own prior-session range/vol (causal, shifted)
    btc["btc_p_rng"] = btc["sess_rng"].shift(1)

    btc_map = {s: (r, e, fl, f7, f30) for s, r, e, fl, f7, f30 in zip(
        btc["start"], btc["rng72"], btc["er5"],
        btc["fnd_last"], btc["fnd7_mean"], btc["fnd30_mean"])}
    _ = btc_map  # BTC uses own

    NEW = ["eth_p_rng", "sol_p_rng", "eth_p_vol", "sol_p_vol", "btc_p_rng", "btc_p_vol"]
    print(f"new features: {NEW} ({time.time()-t0:.0f}s)", flush=True)

    sets = {
        "price only": FEATURES,
        "price+xcoin": FEATURES + NEW,
        "price+fund+xcoin": FEATURES + NEW + [
            "fnd_last", "fnd7_mean", "fnd30_mean", "fnd7_std", "fnd7_abs", "fnd_cum30"],
    }
    for label, feats in sets.items():
        dep_all = np.zeros(len(btc), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = btc[btc["year"] < ty]
            te = btc[btc["year"] == ty]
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
            deploy = p >= best_thr
            dep_all[np.flatnonzero((btc["year"] == ty).to_numpy())[deploy]] = True
            precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(btc, dep_all)
        cum = period_cum(btc, dep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            m = (btc["year"] == ty).to_numpy() & dep
            r = np.where(m, btc["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  {label:18s}: cum={cum:+.2f}% n={int(dep.sum())} "
              f"prec={np.nanmean(precs)*100:.0f}% 2023={by[0]:+.1f}% 2024={by[1]:+.1f}% "
              f"2025={by[2]:+.1f}% 2026={by[3]:+.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
