"""Robustness checks for the SOL price+funding signal."""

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

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def run(df: pd.DataFrame, feats: list[str], seed: int) -> tuple[float, int, float]:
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
            min_samples_leaf=20, random_state=seed)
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
        dep_all[idx] = True
        precs.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
    dep = overlay(df, dep_all)
    return (period_cum(df, dep, TEST_YEARS), int(dep.sum()),
            float(np.nanmean(precs)) * 100 if precs else np.nan)


def main() -> None:
    df = load_cached("SOLUSDT")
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

    sets = {
        "price only": FEATURES,
        "price+fund": FEATURES + FUND_ALL,
        "price+own fund": FEATURES + FUND_FEATURES,
        "fund only": FUND_ALL,
    }
    print("=== SOL robustness: seeds 0/1/2, mean over seeds ===")
    for label, feats in sets.items():
        outs = [run(df, feats, s) for s in (0, 1, 2)]
        cums = [o[0] for o in outs]
        ns = [o[1] for o in outs]
        precs = [o[2] for o in outs]
        print(f"  {label:16s} cum={['%+.1f%%' % c for c in cums]} "
              f"mean={np.mean(cums):+.2f}% n={ns} prec={['%.0f%%' % p for p in precs]}")

    # 2024 loss dissection
    print("\n=== 2024 worst sessions (all SOL 2024 sessions sorted by ret) ===")
    d24 = df[df["year"] == 2024].sort_values("ret")
    for _, r in d24.head(10).iterrows():
        print(f"  {r['start'].strftime('%Y-%m-%d')} ret={r['ret']*100:+.2f}% "
              f"calm={r['calm']} fnd7={r['fnd7_mean']:+.5f} fnd7_std={r['fnd7_std']:.5f} "
              f"btc_fnd7={r['btc_fnd7']:+.5f} rng72={r['rng72']:.3f}")

    # rng72 hard-cap safety net on top of ML deployment
    print("\n=== SOL price+fund + rng72 hard cap ===")
    feats = FEATURES + FUND_ALL
    for cap in (None, 0.10, 0.08, 0.06):
        dep_all = np.zeros(len(df), dtype=bool)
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
            if cap is not None:
                deploy = deploy & (te["rng72"].to_numpy() <= cap)
            idx = te.index[deploy]
            dep_all[idx] = True
        dep = overlay(df, dep_all)
        cum = period_cum(df, dep, TEST_YEARS)
        n = int(dep.sum())
        print(f"  cap={cap}: cum={cum:+.2f}% n={n}")
        for ty in TEST_YEARS:
            m = (df["year"] == ty).to_numpy() & dep
            idx = df.index[m]
            rets = df.loc[idx, "ret"].to_numpy()
            c = float((1 + rets).prod() - 1) * 100 if len(rets) else 0.0
            print(f"    {ty}: n={int(m.sum())} cum={c:+.2f}%")


if __name__ == "__main__":
    main()
