"""SOL 2-day-scale ML (price+funding) walk-forward, vs 3-day baseline +16.3%."""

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
from regime_research import build_features  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str, d2: bool = False) -> pd.DataFrame:
    path = os.path.join(ROOT, "output", "dataset_cache",
                        f"{sym}_w6_l10_d2.pkl" if d2 else f"{sym}.pkl")
    with open(path, "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    t0 = time.time()
    sol = load_cached("SOLUSDT", d2=True)
    sol = sol.reset_index(drop=True)
    # BTC features recomputed at each 2-day session start (causal)
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    raw = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='BTCUSDT' AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn)
    frows = conn.execute(
        "SELECT funding_time, funding_rate FROM funding WHERE symbol='BTCUSDT' ORDER BY funding_time").fetchall()
    conn.close()
    raw["ts_utc"] = pd.to_datetime(raw["ts_utc"], unit="ms", utc=True)
    h1 = raw.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    lr_b = np.log(h1["close"] / h1["close"].shift(1))
    f["er5"] = lr_b.rolling(120).sum().abs() / lr_b.abs().rolling(120).sum()
    fnd = pd.Series([r[1] for r in frows],
                    index=pd.to_datetime([r[0] for r in frows], unit="ms", utc=True))
    fnd7 = fnd.rolling(21, min_periods=3).mean()
    fnd30 = fnd.rolling(90, min_periods=5).mean()
    br72, ber5, bf7, bf30 = [], [], [], []
    for s in sol["start"]:
        t = s.tz_convert("UTC") - timedelta(hours=1)
        br72.append(float(f["rng72"].asof(t)))
        ber5.append(float(f["er5"].asof(t)))
        bf7.append(float(fnd7.asof(t)) if not np.isnan(fnd7.asof(t)) else np.nan)
        bf30.append(float(fnd30.asof(t)) if not np.isnan(fnd30.asof(t)) else np.nan)
    sol["btc_rng72"] = br72
    sol["btc_er5"] = ber5
    sol["btc_fnd_last"] = np.nan
    sol["btc_fnd7"] = bf7
    sol["btc_fnd30"] = bf30
    feats = FEATURES + FUND_ALL
    print(f"2-day SOL dataset: {len(sol)} sessions, calm rate {sol['calm'].mean()*100:.0f}%")

    dep_all = np.zeros(len(sol), dtype=bool)
    precs = []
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
        deploy = p >= best_thr
        dep_all[np.flatnonzero((sol["year"] == ty).to_numpy())[deploy]] = True
        precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
    dep = overlay(sol, dep_all)
    cum = period_cum(sol, dep, TEST_YEARS)
    by = []
    for ty in TEST_YEARS:
        m = (sol["year"] == ty).to_numpy() & dep
        r = np.where(m, sol["ret"].to_numpy(), 0.0)[m]
        by.append(float((1 + r).prod() - 1) * 100)
    print(f"train-sel thr: cum={cum:+7.2f}% n={int(dep.sum())} "
          f"P(calm|dep)={np.nanmean(precs)*100:.0f}% "
          f"2023={by[0]:+.1f}% 2024={by[1]:+.1f}% 2025={by[2]:+.1f}% 2026={by[3]:+.1f}%")

    # fixed threshold 0.60 (SOL best on 3d)
    oos_prob = np.full(len(sol), np.nan)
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
        oos_prob[np.flatnonzero((sol["year"] == ty).to_numpy())] = \
            mdl.predict_proba(Xte)[:, 1]
    for fthr in (0.55, 0.60, 0.65):
        fd = np.zeros(len(sol), dtype=bool)
        for ty in TEST_YEARS:
            m = sol["year"] == ty
            fd[np.flatnonzero(m.to_numpy())[oos_prob[m.to_numpy()] >= fthr]] = True
        fdep = overlay(sol, fd)
        cum = period_cum(sol, fdep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            mm = (sol["year"] == ty).to_numpy() & fdep
            r = np.where(mm, sol["ret"].to_numpy(), 0.0)[mm]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"fixed thr={fthr:.2f}: cum={cum:+7.2f}% n={int(fdep.sum())} "
              f"2023={by[0]:+.1f}% 2024={by[1]:+.1f}% 2025={by[2]:+.1f}% 2026={by[3]:+.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
