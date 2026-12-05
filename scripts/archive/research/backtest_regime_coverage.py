"""Per-year range coverage audit: how many true ranges does each strategy catch?

For SOL/ETH: count true calm sessions per year (ex-post), then measure how many
each strategy (ML, state-follow, rules) deploys and what fraction of true calms
it catches.  Exposes which years are coverage shortfalls (the imbalance source).

Usage:
  python scripts/backtest_regime_coverage.py
"""

from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def ml_deploy(df: pd.DataFrame, feats) -> np.ndarray:
    dep_all = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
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
        dep_all[np.flatnonzero((df["year"] == ty).to_numpy())[p >= best_thr]] = True
    return dep_all


def statefollow_deploy(df: pd.DataFrame, er_enter: float) -> np.ndarray:
    roll_lo = df["sess_rng"].rolling(52, min_periods=20).quantile(0.25).shift(1)
    roll_hi = df["sess_rng"].rolling(52, min_periods=20).quantile(0.60).shift(1)
    n = len(df)
    deploy = np.zeros(n, dtype=bool)
    active = False
    for i in range(1, n):
        p = df.iloc[i - 1]
        lo, hi = roll_lo.iloc[i - 1], roll_hi.iloc[i - 1]
        if np.isnan(lo) or np.isnan(hi):
            active = False
        elif active:
            if p["sess_rng"] > hi * 1.25 or p["sess_er"] > 0.65:
                active = False
        else:
            if lo <= p["sess_rng"] <= hi and p["sess_er"] < er_enter:
                active = True
        deploy[i] = active
    return deploy


def main() -> None:
    t0 = time.time()
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = load_cached(sym)
        btc = load_cached("BTCUSDT")
        idx = set(df["start"]).intersection(btc["start"])
        df = df[df["start"].isin(idx)].reset_index(drop=True)
        btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
        df["btc_rng72"] = btc["rng72"]
        df["btc_er5"] = btc["er5"]
        df["btc_fnd_last"] = btc["fnd_last"]
        df["btc_fnd7"] = btc["fnd7_mean"]
        df["btc_fnd30"] = btc["fnd30_mean"]
        feats = FEATURES + FUND_ALL

        dep_ml = ml_deploy(df, feats)
        dep_sf = statefollow_deploy(df, 0.50)
        print(f"\n=== {sym} per-year range coverage (blind 2023-2026) ===")
        print(f"  year  true_calm  ML_dep  ML_hit  ML_cov%  SF_dep  SF_hit  SF_cov%")
        for ty in TEST_YEARS:
            m = df["year"] == ty
            true_calm = int((m & (df["calm"] == 1)).sum())
            ml_dep = int((m & dep_ml).sum())
            ml_hit = int((m & dep_ml & (df["calm"] == 1)).sum())
            sf_dep = int((m & dep_sf).sum())
            sf_hit = int((m & dep_sf & (df["calm"] == 1)).sum())
            ml_cov = ml_hit / true_calm * 100 if true_calm else 0
            sf_cov = sf_hit / true_calm * 100 if true_calm else 0
            print(f"  {ty}  {true_calm:8d}  {ml_dep:6d}  {ml_hit:6d}  "
                  f"{ml_cov:6.0f}%  {sf_dep:5d}  {sf_hit:5d}  {sf_cov:5.0f}%")
        # yearly returns of each strategy (fixed grid)
        print("  yearly returns (fixed-grid execution):")
        for ty in TEST_YEARS:
            for name, dep in (("ML", dep_ml), ("SF", dep_sf)):
                mm = (df["year"] == ty).to_numpy() & dep
                r = np.where(mm, df["ret"].to_numpy(), 0.0)[mm]
                c = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
                print(f"    {ty} {name}: {c:+.2f}%")
        rolling_ml_coverage(df, feats, 122)
        rolling_ml_coverage(df, feats, 244)
        print(f"\ndone in {time.time()-t0:.0f}s")


def rolling_ml_coverage(df: pd.DataFrame, feats, window: int) -> None:
    """ML with rolling training window: per-year coverage."""
    print(f"\n  rolling-window ML coverage (window={window} sessions):")
    for ty in TEST_YEARS:
        te = df[df["year"] == ty]
        tr = df[df["year"] < ty].tail(window)
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["calm"])
        p = mdl.predict_proba(Xte)[:, 1]
        true_calm = int((te["calm"] == 1).sum())
        for thr in (0.5, 0.6):
            dep = p >= thr
            hit = int((dep & (te["calm"] == 1)).sum())
            cov = hit / true_calm * 100 if true_calm else 0
            print(f"    {ty} thr{thr}: depl={int(dep.sum()):3d} hit={hit:3d} "
                  f"cov={cov:4.0f}%")


if __name__ == "__main__":
    main()
