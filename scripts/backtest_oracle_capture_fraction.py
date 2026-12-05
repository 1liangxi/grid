"""Test whether top 1/3 by out-of-sample calm probability captures 1/3 of oracle."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def oos_calm_prob(df: pd.DataFrame, feats: list[str]) -> np.ndarray:
    p = np.full(len(df), np.nan)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = make_model()
        mdl.fit(Xtr, tr["calm"])
        p[np.flatnonzero((df["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]
    return p


def top_frac_dep(df: pd.DataFrame, p: np.ndarray, frac: float) -> np.ndarray:
    dep = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        idx = np.flatnonzero((df["year"] == ty).to_numpy())
        k = max(1, int(len(idx) * frac))
        order = idx[np.argsort(p[idx])[-k:]]
        dep[order] = True
    return overlay(df, dep)


def random_dep(df: pd.DataFrame, frac: float, rng: np.random.Generator) -> np.ndarray:
    dep = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        idx = np.flatnonzero((df["year"] == ty).to_numpy())
        k = max(1, int(len(idx) * frac))
        dep[rng.choice(idx, size=k, replace=False)] = True
    return overlay(df, dep)


def main() -> None:
    t0 = time.time()
    btc_base = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    frac = 1 / 3
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc_base)
        feats = FEATURES + FUND_ALL
        p = oos_calm_prob(df, feats)
        dep = top_frac_dep(df, p, frac)
        oracle_dep = overlay(df, (df["calm"] == 1).to_numpy())
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        deployed_cum = period_cum(df, dep, TEST_YEARS)
        oracle_cum = period_cum(df, oracle_dep, TEST_YEARS)
        n_dep = int((m & dep).sum())
        n_oracle = int((m & oracle_dep).sum())
        prec = float(df.loc[m & dep, "calm"].mean() * 100) if n_dep else 0.0
        capture = deployed_cum / oracle_cum * 100 if oracle_cum else 0.0

        rng = np.random.default_rng(0)
        sims = []
        for _ in range(500):
            rd = random_dep(df, frac, rng)
            sims.append(period_cum(df, rd, TEST_YEARS))
        sims = np.array(sims)
        print(f"\n=== {sym} top 1/3 by calm probability ===")
        print(f"  oracle: {oracle_cum:+.2f}% over {n_oracle} sessions")
        print(f"  deployed: {deployed_cum:+.2f}% over {n_dep} sessions, precision={prec:.0f}%")
        print(f"  captured fraction of oracle: {capture:.0f}%")
        print(f"  random same-size: mean={sims.mean():+.2f}% p5={np.percentile(sims,5):+.2f}% "
              f"p95={np.percentile(sims,95):+.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
