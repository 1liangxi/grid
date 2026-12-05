"""Reproduce the SOL B-set result and isolate the discrepancy with the
deep-dive (which adds a nunique>1 feature filter)."""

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


def fit_predict(df, feats, ty, use_filter):
    tr = df[df["year"] < ty]
    te = df[df["year"] == ty]
    keep = [c for c in feats if tr[c].nunique() > 1] if use_filter else list(feats)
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
    return best_thr, deploy, keep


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
    feats = FEATURES + FUND_ALL

    raw = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        thr, deploy, keep = fit_predict(df, feats, ty, use_filter=False)
        raw[np.flatnonzero(df["year"] == ty)[deploy]] = True
    for label, mask in (("raw", raw), ("overlay", overlay(df, raw))):
        total_n, years = 0, []
        for ty in TEST_YEARS:
            m = (df["year"] == ty).to_numpy() & mask
            idx = df.index[m]
            rets = df.loc[idx, "ret"].to_numpy()
            cum = float((1 + rets).prod() - 1) * 100 if len(rets) else 0.0
            years.append(cum)
            total_n += int(m.sum())
            prec = float(df.loc[idx, "calm"].mean() * 100) if len(rets) else np.nan
            print(f"  {label} {ty}: n={int(m.sum())} cum={cum:+.2f}% P(calm)={prec:.1f}%")
        prod = 1.0
        for c in years:
            prod *= 1 + c / 100
        print(f"  {label} TOTAL n={total_n} compound={(prod-1)*100:+.2f}%")
        print()


if __name__ == "__main__":
    main()
