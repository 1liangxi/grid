"""ETH calm classifier with BTC-relative features (drift cancellation).

ETH calm sessions are consistently profitable (+0.6~1.0%/session, all years)
but absolute features drift across regimes (calm rng72: 0.065 in 2023 vs 0.104
in 2025).  BTC-relative ratios (ETH/BTC) cancel the market-wide drift and may
make calm recognisable causally.

Usage:
  python scripts/backtest_eth_relative.py
"""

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
    eth = load_cached("ETHUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(eth["start"]).intersection(btc["start"])
    eth = eth[eth["start"].isin(idx)].set_index("start").sort_index()
    btc = btc[btc["start"].isin(idx)].set_index("start").sort_index()
    print(f"aligned: {len(eth)}")

    # relative features (causal, from session-start features)
    rel = pd.DataFrame(index=eth.index)
    for a in ("rng72", "er5", "er10", "atr_c", "rng5", "rng10", "vol20", "ret5", "ret10"):
        rel[f"{a}_rel"] = eth[a] / btc[a].replace(0, np.nan)
    rel["er5_diff"] = eth["er5"] - btc["er5"]
    rel["rng72_diff"] = eth["rng72"] - btc["rng72"]
    eth = eth.join(rel)
    eth["btc_rng72"] = btc["rng72"]
    eth["btc_er5"] = btc["er5"]
    eth["btc_fnd7"] = btc["fnd7_mean"]
    eth["btc_fnd30"] = btc["fnd30_mean"]
    eth["btc_fnd_last"] = btc["fnd_last"]

    REL_FEATS = [c for c in rel.columns] + ["btc_rng72", "btc_er5", "btc_fnd7", "btc_fnd30"]
    FUND_ALL2 = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
    print(f"relative features: {len(REL_FEATS)}")
    print("calm feature means by year (relative):")
    for y in sorted(eth["year"].unique()):
        calm = eth[(eth["year"] == y) & (eth["calm"] == 1)]
        if len(calm) >= 5:
            print(f"  {y}: rng72_rel={calm['rng72_rel'].mean():.3f} "
                  f"er5_rel={calm['er5_rel'].mean():.3f} "
                  f"atr_rel={calm['atr_c_rel'].mean():.3f} "
                  f"er5_diff={calm['er5_diff'].mean():.3f}")

    sets = {
        "price only": FEATURES,
        "price+rel": FEATURES + REL_FEATS,
        "rel only": REL_FEATS,
        "price+fund": FEATURES + FUND_ALL2,
        "price+rel+fund": FEATURES + REL_FEATS + FUND_ALL2,
    }
    # deep-dive rel-only deployments for 2024
    feats = REL_FEATS
    print("\n=== rel only 2024 deployment detail ===")
    tr = eth[eth["year"] < 2024]
    te = eth[eth["year"] == 2024]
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
        c = period_cum(tr, d, list(range(2020, 2024)))
        if c > best_c:
            best_thr, best_c = thr, c
    p = mdl.predict_proba(Xte)[:, 1]
    deploy = p >= best_thr
    if deploy.any():
        dep = te[deploy]
        print(f"  thr={best_thr} deploys={int(deploy.sum())} "
              f"calm_rate={(dep['calm']==1).mean()*100:.0f}%")
        for dt, r in dep.iterrows():
            print(f"    {dt.strftime('%Y-%m-%d')} ret={r['ret']*100:+.2f}% "
                  f"calm={r['calm']} rng72_rel={r['rng72_rel']:.2f} "
                  f"er5_rel={r['er5_rel']:.2f} atr_rel={r['atr_c_rel']:.2f} "
                  f"btc_rng72={r['btc_rng72']:.3f} eth_rng72={r['rng72']:.3f}")

    print("\n=== ETH walk-forward (blind 2023-2026) ===")
    for label, feats in sets.items():
        dep_all = np.zeros(len(eth), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = eth[eth["year"] < ty]
            te = eth[eth["year"] == ty]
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
            pos = np.flatnonzero((eth["year"] == ty).to_numpy())[deploy]
            dep_all[pos] = True
            precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(eth, dep_all)
        cum = period_cum(eth, dep, TEST_YEARS)
        n = int(dep.sum())
        by = []
        for ty in TEST_YEARS:
            m = (eth["year"] == ty).to_numpy() & dep
            r = np.where(m, eth["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  {label:16s}: cum={cum:+.2f}% n={n} prec={np.nanmean(precs)*100:.0f}% "
              f"2023={by[0]:+.1f}% 2024={by[1]:+.1f}% 2025={by[2]:+.1f}% 2026={by[3]:+.1f}%")


if __name__ == "__main__":
    main()
