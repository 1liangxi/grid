"""SOL: regression (predict session ret) + cost-sensitive classification."""

from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import GradientBoostingRegressor, HistGradientBoostingClassifier  # noqa: E402
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor  # noqa: E402

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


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
    print(f"data ready ({time.time()-t0:.0f}s)")

    def run_deploy(pred_scores: np.ndarray, deploy_mask: np.ndarray,
                   tr: pd.DataFrame, te: pd.DataFrame) -> np.ndarray:
        """Select threshold on training by grid return, apply on test."""
        best_thr, best_c = None, -10**9
        p_tr = pred_scores[0]
        # pred_scores[0] is training scores, but simpler: use percentile on train
        for q in (0.5, 0.6, 0.7, 0.8):
            thr = np.quantile(p_tr, q)
            d = overlay(tr, deploy_mask[0] & (p_tr >= thr))
            c = period_cum(tr, d, list(range(2020, int(tr["year"].iloc[0]))))
            if c > best_c:
                best_thr, best_c = q, c
        thr = np.quantile(pred_scores[0], best_thr)
        return deploy_mask[1] & (pred_scores[1] >= thr)

    variants = {
        "HGBreg top": ("reg", HistGradientBoostingRegressor(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)),
        "GBreg top": ("reg", GradientBoostingRegressor(
            n_estimators=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)),
        "RFreg top": ("reg", RandomForestRegressor(
            n_estimators=500, max_depth=6, min_samples_leaf=20,
            random_state=0, n_jobs=2)),
        "HGB balanced": ("cls", HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0, class_weight="balanced")),
    }
    print("\n=== SOL regression & cost-sensitive (blind 2023-2026) ===")
    for name, (kind, mdl) in variants.items():
        dep_all = np.zeros(len(sol), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = sol[sol["year"] < ty]
            te = sol[sol["year"] == ty]
            keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
            Xtr = tr[keep].fillna(tr[keep].median())
            Xte = te[keep].fillna(tr[keep].median())
            if kind == "reg":
                mdl.fit(Xtr, tr["ret"])
                p_tr = mdl.predict(Xtr)
                p_te = mdl.predict(Xte)
                # deploy sessions with positive predicted ret (top via training q)
                best_q, best_c = 0.5, -10**9
                for q in (0.5, 0.55, 0.6, 0.65, 0.7):
                    thr = np.quantile(p_tr, q)
                    d = overlay(tr, p_tr >= thr)
                    c = period_cum(tr, d, list(range(2020, ty)))
                    if c > best_c:
                        best_q, best_c = q, c
                thr = np.quantile(p_tr, best_q)
                deploy = p_te >= thr
            else:
                mdl.fit(Xtr, tr["calm"])
                best_thr, best_c = None, -10**9
                for thr in THRESHOLDS:
                    p_tr = mdl.predict_proba(Xtr)[:, 1]
                    d = overlay(tr, p_tr >= thr)
                    c = period_cum(tr, d, list(range(2020, ty)))
                    if c > best_c:
                        best_thr, best_c = thr, c
                p_te = mdl.predict_proba(Xte)[:, 1]
                deploy = p_te >= best_thr
            dep_all[np.flatnonzero((sol["year"] == ty).to_numpy())[deploy]] = True
            precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(sol, dep_all)
        cum = period_cum(sol, dep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            m = (sol["year"] == ty).to_numpy() & dep
            r = np.where(m, sol["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  {name:13s}: cum={cum:+7.2f}% n={int(dep.sum()):3d} "
              f"P(calm|dep)={np.nanmean(precs)*100:4.0f}% "
              f"2023={by[0]:+6.1f}% 2024={by[1]:+6.1f}% "
              f"2025={by[2]:+6.1f}% 2026={by[3]:+6.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
