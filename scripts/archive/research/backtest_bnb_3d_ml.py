"""BNB 3-day session dataset and price-only calm ML."""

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

from backtest_calm_ml import FEATURES, build_dataset, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import TEST_YEARS, THRESHOLDS  # noqa: E402


def load_btc_base():
    with open(os.path.join(ROOT, "output", "dataset_cache", "BTCUSDT.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    t0 = time.time()
    sym = "BNBUSDT"
    print("building BNB dataset ...", flush=True)
    df = build_dataset(sym)
    btc = load_btc_base()
    btc_map = {s: (rng, er) for s, rng, er in zip(btc["start"], btc["rng72"], btc["er5"])}
    vals = [btc_map.get(s, (np.nan, np.nan)) for s in df["start"]]
    df["btc_rng72"] = [v[0] for v in vals]
    df["btc_er5"] = [v[1] for v in vals]

    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    all_ret = df.loc[m, "ret"].to_numpy()
    all_cum = float((1 + all_ret).prod() - 1) * 100
    oracle_dep = overlay(df, (df["calm"] == 1).to_numpy())
    oracle_cum = period_cum(df, oracle_dep, TEST_YEARS)
    print(f"all sessions full grid: {all_cum:+.2f}%")
    print(f"oracle calm: {oracle_cum:+.2f}%")

    print("=== BNB price-only calm ML ===", flush=True)
    for thr in THRESHOLDS:
        dep_all = np.zeros(len(df), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            te = df[df["year"] == ty]
            keep = [c for c in FEATURES if tr[c].nunique() > 1]
            Xtr = tr[keep].fillna(tr[keep].median())
            Xte = te[keep].fillna(tr[keep].median())
            mdl = HistGradientBoostingClassifier(
                max_iter=300, learning_rate=0.05, max_depth=4,
                min_samples_leaf=20, random_state=0)
            mdl.fit(Xtr, tr["calm"])
            p = mdl.predict_proba(Xte)[:, 1]
            deploy = p >= thr
            idx = te.index[deploy]
            dep_all[idx] = True
            precs.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
        dep = overlay(df, dep_all)
        cum = period_cum(df, dep, TEST_YEARS)
        print(
            f"  thr={thr}: cum={cum:+.2f}% n={int(dep_all.sum())} "
            f"prec={np.nanmean(precs)*100:.1f}%",
            flush=True,
        )

    # train-selected threshold
    sel_dep = np.zeros(len(df), dtype=bool)
    sel_precs = []
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = [c for c in FEATURES if tr[c].nunique() > 1]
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
        idx = te.index[deploy]
        sel_dep[idx] = True
        sel_precs.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
    dep = overlay(df, sel_dep)
    print(
        f"  train-selected: cum={period_cum(df, dep, TEST_YEARS):+.2f}% "
        f"n={int(dep.sum())} prec={np.nanmean(sel_precs)*100:.1f}%"
    )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
