"""SOL ML under different disaster-stop buffers (BTC default 6% vs tighter)."""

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


def load(p: str, sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, p), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    t0 = time.time()
    btc = load("output/dataset_cache/BTCUSDT.pkl", "BTCUSDT")
    paths = {6: "output/dataset_cache/SOLUSDT.pkl",
             5: "output/dataset_cache/SOLUSDT_w6_l10_d3_db5.pkl",
             4: "output/dataset_cache/SOLUSDT_w6_l10_d3_db4.pkl"}
    for db in (6, 5, 4):
        sol = load(paths[db], "SOLUSDT")
        idx = set(sol["start"]).intersection(btc["start"])
        sol = sol[sol["start"].isin(idx)].reset_index(drop=True)
        b2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
        sol["btc_rng72"] = b2["rng72"]
        sol["btc_er5"] = b2["er5"]
        sol["btc_fnd_last"] = b2["fnd_last"]
        sol["btc_fnd7"] = b2["fnd7_mean"]
        sol["btc_fnd30"] = b2["fnd30_mean"]
        feats = FEATURES + FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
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
        cum = period_cum(sol, dep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            m = (sol["year"] == ty).to_numpy() & dep
            r = np.where(m, sol["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"disaster={db}%: ML blind={cum:+7.2f}% n={int(dep.sum())} "
              f"2023={by[0]:+.1f}% 2024={by[1]:+.1f}% 2025={by[2]:+.1f}% 2026={by[3]:+.1f}%",
              flush=True)
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
