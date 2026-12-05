"""ETH rolling-window ML: per-year returns (fixed grid) vs full-history."""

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


def main() -> None:
    t0 = time.time()
    for sym in ("ETHUSDT", "SOLUSDT"):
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
        print(f"\n=== {sym} rolling-window ML returns (fixed grid) ===")
        for label, window in (("full", None), ("roll122", 122), ("roll244", 244)):
            dep_all = np.zeros(len(df), dtype=bool)
            for ty in TEST_YEARS:
                tr = df[df["year"] < ty]
                te = df[df["year"] == ty]
                if window:
                    tr = tr.tail(window)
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
            dep = overlay(df, dep_all)
            cum = period_cum(df, dep, TEST_YEARS)
            by = []
            for ty in TEST_YEARS:
                m = (df["year"] == ty).to_numpy() & dep
                r = np.where(m, df["ret"].to_numpy(), 0.0)[m]
                by.append(float((1 + r).prod() - 1) * 100)
            print(f"  {label:8s}: blind={cum:+7.2f}% n={int(dep.sum()):3d} "
                  f"2023={by[0]:+6.1f}% 2024={by[1]:+6.1f}% "
                  f"2025={by[2]:+6.1f}% 2026={by[3]:+6.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
