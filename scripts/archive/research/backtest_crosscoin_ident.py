"""Cross-coin aided identification: relax ETH/SOL deploy threshold when BTC is
calm (P(calm|BTC calm) ~56-58% vs base 28-30%).  Walk-forward blind.

Hypothesis: BTC calm is a verified market-calm signal; using it as a prior can
lift ETH/SOL range coverage (and thus notional returns) without overfitting.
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


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = load_cached(sym)
        idx = set(df["start"]).intersection(btc["start"])
        df = df[df["start"].isin(idx)].reset_index(drop=True)
        b = btc[btc["start"].isin(idx)].reset_index(drop=True)
        df["btc_rng72"] = b["rng72"]
        df["btc_er5"] = b["er5"]
        df["btc_fnd_last"] = b["fnd_last"]
        df["btc_fnd7"] = b["fnd7_mean"]
        df["btc_fnd30"] = b["fnd30_mean"]
        df["btc_calm_prev"] = (b["calm"] == 1).astype(int).shift(1)
        feats = FEATURES + FUND_ALL

        # OOS probs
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

        def blind(rets, dep):
            m = np.isin(df["year"].to_numpy(), TEST_YEARS)
            r = np.where(m & dep, rets, 0.0)[m]
            return float((1 + r).prod() - 1) * 100

        print(f"\n=== {sym}: cross-coin aided identification ===")
        ret = df["ret"].to_numpy()
        btc_calm = df["btc_calm_prev"].to_numpy() == 1
        # baseline: train-sel threshold
        dep = np.zeros(len(df), dtype=bool)
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            te = df[df["year"] == ty]
            keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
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
            pos = np.flatnonzero((df["year"] == ty).to_numpy())
            dep[pos[p_all[pos] >= best_thr]] = True
        dep = overlay(df, dep)
        print(f"  baseline: blind={blind(ret, dep):+7.2f}% deployed={int(dep.sum())}")
        # cross-coin: lower threshold when BTC calm
        for relax in (0.05, 0.1, 0.15):
            dep2 = np.zeros(len(df), dtype=bool)
            for ty in TEST_YEARS:
                tr = df[df["year"] < ty]
                te = df[df["year"] == ty]
                keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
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
                pos = np.flatnonzero((df["year"] == ty).to_numpy())
                p_te = p_all[pos]
                btc_calm_te = btc_calm[pos]
                deploy = (p_te >= best_thr) | (btc_calm_te & (p_te >= best_thr - relax))
                dep2[pos[deploy]] = True
            dep2 = overlay(df, dep2)
            cum = blind(ret, dep2)
            by = {}
            for ty in TEST_YEARS:
                mm = (df["year"] == ty).to_numpy() & dep2
                rr = np.where(mm, ret, 0.0)[mm]
                by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
            print(f"  relax={relax:.2f} when BTC calm: blind={cum:+7.2f}% "
                  f"deployed={int(dep2.sum())} years={by}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
