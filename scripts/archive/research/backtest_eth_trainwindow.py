"""ETH ML: does training-window choice explain poor OOS precision?

Full-history training (2020-2022 extremes) may mismatch the mild 2023-2026
test regime.  Compare: full history vs rolling 1y / 2y training windows.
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

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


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
    feats = FEATURES + FUND_ALL

    print("=== ETH ML precision by training window (OOS, blind 2023-2026) ===")
    for label, train_win in (("full history", None), ("rolling 2y (244)", 244),
                             ("rolling 1y (122)", 122)):
        precs = []
        for ty in TEST_YEARS:
            te = eth[eth["year"] == ty]
            tr = eth[eth["year"] < ty]
            if train_win is not None:
                tr = tr.tail(train_win)
            keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
            Xtr = tr[keep].fillna(tr[keep].median())
            Xte = te[keep].fillna(tr[keep].median())
            mdl = HistGradientBoostingClassifier(
                max_iter=300, learning_rate=0.05, max_depth=4,
                min_samples_leaf=20, random_state=0)
            mdl.fit(Xtr, tr["calm"])
            p = mdl.predict_proba(Xte)[:, 1]
            for thr in (0.5, 0.6):
                dep = p >= thr
                if dep.any():
                    prec = float(te["calm"].to_numpy()[dep].mean() * 100)
                    precs.append(prec)
                    print(f"  {label} test{ty} thr{thr}: n={int(dep.sum())} "
                          f"prec={prec:.0f}%", flush=True)
        if precs:
            print(f"  {label}: mean precision = {np.mean(precs):.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
