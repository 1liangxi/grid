"""ETH range-recognition accuracy: precision / recall / F1 for all methods."""

from __future__ import annotations

import os
import pickle
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def metrics(calm_true: np.ndarray, deploy: np.ndarray) -> dict:
    tp = int((deploy & calm_true).sum())
    prec = tp / max(int(deploy.sum()), 1)
    rec = tp / max(int(calm_true.sum()), 1)
    f1 = 2 * prec * rec / max(prec + rec, 1e-9)
    return {"n": int(deploy.sum()), "prec": prec * 100, "rec": rec * 100, "f1": f1 * 100}


def main() -> None:
    t0 = time.time()
    eth = load_cached("ETHUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(eth["start"]).intersection(btc["start"])
    eth = eth[eth["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    eth["btc_rng72"] = btc["rng72"]
    eth["btc_er5"] = btc["er5"]
    eth["btc_fnd_last"] = btc["fnd_last"]
    eth["btc_fnd7"] = btc["fnd7_mean"]
    eth["btc_fnd30"] = btc["fnd30_mean"]

    blind = eth["year"].isin(TEST_YEARS)
    y = eth["calm"].to_numpy()
    print(f"ETH blind-period calm base rate: {y[blind].mean()*100:.0f}% "
          f"({int(blind.sum())} sessions)")

    def oos_probs(feats) -> np.ndarray:
        p_all = np.full(len(eth), np.nan)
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
            p_all[np.flatnonzero((eth["year"] == ty).to_numpy())] = \
                mdl.predict_proba(Xte)[:, 1]
        return p_all

    print("\n=== precision / recall / F1 (blind 2023-2026, deploy = prob>=thr) ===")
    results = {}
    for name, feats in (("price only", FEATURES), ("price+fund", FEATURES + FUND_ALL)):
        p = oos_probs(feats)
        for thr in (0.5, 0.6, 0.7):
            m = metrics(y[blind], p[blind] >= thr)
            results[f"{name} thr{thr}"] = m
            print(f"  {name:12s} thr={thr:.1f}: n={m['n']:3d} "
                  f"precision={m['prec']:5.1f}% recall={m['rec']:5.1f}% F1={m['f1']:5.1f}%")

    # rule: rng72 percentile + er5
    w = 52
    p70 = eth["rng72"].rolling(w, min_periods=20).quantile(0.70).shift(1)
    for er_thr in (0.35, 0.45, 0.55):
        dep = (eth["rng72"] <= p70) & (eth["er5"] < er_thr)
        m = metrics(y[blind], dep.to_numpy()[blind])
        print(f"  rule rng<=p70&er5<{er_thr}: n={m['n']:3d} "
              f"precision={m['prec']:5.1f}% recall={m['rec']:5.1f}% F1={m['f1']:5.1f}%")

    # low funding rate rule
    for fabs in (0.00010, 0.00015, 0.00020):
        dep = (eth["fnd7_abs"] < fabs) & (eth["rng72"] <= p70)
        m = metrics(y[blind], dep.to_numpy()[blind])
        print(f"  rule rng<=p70&fnd<{fabs}: n={m['n']:3d} "
              f"precision={m['prec']:5.1f}% recall={m['rec']:5.1f}% F1={m['f1']:5.1f}%")

    # relative (ETH/BTC) features ML
    rel = pd.DataFrame(index=eth.index)
    for a in ("rng72", "er5", "atr_c", "rng10"):
        rel[f"{a}_rel"] = eth[a] / btc[a].replace(0, np.nan)
    eth2 = pd.concat([eth, rel], axis=1)
    rel_feats = list(rel.columns)
    # oos probs for rel features using eth2
    p_all = np.full(len(eth2), np.nan)
    for ty in TEST_YEARS:
        tr = eth2[eth2["year"] < ty]
        te = eth2[eth2["year"] == ty]
        keep = list(dict.fromkeys(c for c in rel_feats if tr[c].nunique() > 1))
        if not keep:
            continue
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["calm"])
        p_all[np.flatnonzero((eth2["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]
    for thr in (0.5, 0.6, 0.7):
        m = metrics(y[blind], p_all[blind] >= thr)
        print(f"  rel-only      thr={thr:.1f}: n={m['n']:3d} "
              f"precision={m['prec']:5.1f}% recall={m['rec']:5.1f}% F1={m['f1']:5.1f}%")
    # per-year precision of rel-only thr=0.5
    print("\n  rel-only thr=0.5 per-year precision:")
    for ty in TEST_YEARS:
        m = (eth2["year"] == ty).to_numpy() & (p_all >= 0.5)
        if m.sum():
            print(f"    {ty}: n={int(m.sum())} precision={y[m].mean()*100:.0f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
