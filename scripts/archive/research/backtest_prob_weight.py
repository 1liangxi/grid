"""Probability-weighted position sizing vs binary deployment (SOL first).

Binary: deploy 100% if p >= thr.  Weighted: position = f(p), capturing the
continuous information (low-p true ranges still earn a bit, high-p false
ranges only lose a bit).  Compare blind returns.

Usage:
  python scripts/backtest_prob_weight.py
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


def oos_probs(df: pd.DataFrame, feats) -> np.ndarray:
    p_all = np.full(len(df), np.nan)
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
        p_all[np.flatnonzero((df["year"] == ty).to_numpy())] = \
            mdl.predict_proba(Xte)[:, 1]
    return p_all


def main() -> None:
    t0 = time.time()
    sym = "SOLUSDT"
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
    p = oos_probs(df, FEATURES + FUND_ALL)
    print(f"{sym}: OOS probs ready ({time.time()-t0:.0f}s)")

    def blind_w(ret, w):
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        r = np.where(m, ret * w, 0.0)[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (df["year"] == ty).to_numpy()
            rr = np.where(mm, ret * w, 0.0)[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        return cum, by

    ret = df["ret"].to_numpy()
    print("\n=== binary vs weighted ===")
    # binary (train-sel threshold)
    dep_all = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in (FEATURES + FUND_ALL) if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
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
        dep_all[np.flatnonzero((df["year"] == ty).to_numpy())[p[(df["year"] == ty).to_numpy()] >= best_thr]] = True
    dep = overlay(df, dep_all)
    cum, by = blind_w(ret, dep.astype(float))
    print(f"  binary (train-sel): blind={cum:+7.2f}% years={by}")
    for fthr in (0.55, 0.60, 0.65):
        dep = p >= fthr
        cum, by = blind_w(ret, dep.astype(float))
        print(f"  binary thr={fthr}: blind={cum:+7.2f}% years={by}")
    # weighted variants
    w_lin = np.clip(p, 0, 1)
    cum, by = blind_w(ret, w_lin)
    print(f"  weight linear p: blind={cum:+7.2f}% years={by}")
    w_mid = np.clip((p - 0.4) / 0.4, 0, 1)
    cum, by = blind_w(ret, w_mid)
    print(f"  weight (p-0.4)/0.4: blind={cum:+7.2f}% years={by}")
    # step
    w_step = np.where(p >= 0.7, 1.0, np.where(p >= 0.6, 0.7,
                     np.where(p >= 0.5, 0.4, 0.0)))
    cum, by = blind_w(ret, w_step)
    print(f"  weight step: blind={cum:+7.2f}% years={by}")
    # squared
    w_sq = np.clip(p, 0, 1) ** 2
    cum, by = blind_w(ret, w_sq)
    print(f"  weight p^2: blind={cum:+7.2f}% years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
