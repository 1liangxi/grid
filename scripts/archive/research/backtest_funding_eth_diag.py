"""Diagnose why price+funding ML fails on ETH: rate-quartile returns,
calm definition check, and targeted low-rate filters."""

from __future__ import annotations

import os
import pickle
import sys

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

SYM = "ETHUSDT"
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    df = load_cached(SYM)
    btc = load_cached("BTCUSDT")
    btc_map = {s: (r, e, fl, f7, f30) for s, r, e, fl, f7, f30 in zip(
        btc["start"], btc["rng72"], btc["er5"],
        btc["fnd_last"], btc["fnd7_mean"], btc["fnd30_mean"])}
    vals = [btc_map.get(s, (np.nan,) * 5) for s in df["start"]]
    df["btc_rng72"] = [v[0] for v in vals]
    df["btc_er5"] = [v[1] for v in vals]
    df["btc_fnd_last"] = [v[2] for v in vals]
    df["btc_fnd7"] = [v[3] for v in vals]
    df["btc_fnd30"] = [v[4] for v in vals]

    print(f"=== {SYM} diagnostics ===")
    calm = df[df["calm"] == 1]
    trend = df[df["calm"] == 0]
    print(f"sessions: total={len(df)} calm={len(calm)} trend={len(trend)}")
    print(f"calm avg ret: {calm['ret'].mean()*100:+.3f}%  trend avg ret: {trend['ret'].mean()*100:+.3f}%")

    # calm rate distribution
    print("\nfnd7_mean quartile -> avg session ret (all sessions):")
    q = pd.qcut(df["fnd7_mean"], 4, labels=False, duplicates="drop")
    for qi in sorted(q.dropna().unique()):
        m = q == qi
        c = df.loc[m]
        print(f"  q{int(qi)+1}: n={int(m.sum())} avg={c['ret'].mean()*100:+.3f}% "
              f"calm_rate={c['calm'].mean()*100:.0f}%")

    # calm sessions by rate quartile
    print("\nfnd7_mean quartile -> avg ret (CALM sessions only):")
    for qi in sorted(q.dropna().unique()):
        m = q == qi
        c = df.loc[m & (df["calm"] == 1)]
        if len(c):
            print(f"  q{int(qi)+1}: n={len(c)} avg={c['ret'].mean()*100:+.3f}% "
                  f"win={ (c['ret']>0).mean()*100:.0f}%")

    # walk-forward with low-rate filter on top of ML
    feats = FEATURES + FUND_ALL
    print("\n=== ML price+fund + low-rate (fnd7_mean < t) filter ===")
    for t in (None, 0.00010, 0.00005, 0.0, -0.00005):
        dep_all = np.zeros(len(df), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            te = df[df["year"] == ty]
            keep = [c for c in feats if tr[c].nunique() > 1]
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
            if t is not None:
                deploy = deploy & (te["fnd7_mean"].to_numpy() < t)
            idx = te.index[deploy]
            dep_all[idx] = True
            precs.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
        dep = overlay(df, dep_all)
        cum = period_cum(df, dep, TEST_YEARS)
        n = int(dep.sum())
        by = []
        for ty in TEST_YEARS:
            m = (df["year"] == ty).to_numpy() & dep
            r = np.where(m, df["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  fnd7<{t}: cum={cum:+.2f}% n={n} 2023={by[0]:+.1f}% 2024={by[1]:+.1f}% "
              f"2025={by[2]:+.1f}% 2026={by[3]:+.1f}% prec={np.nanmean(precs)*100:.0f}%")


if __name__ == "__main__":
    main()
