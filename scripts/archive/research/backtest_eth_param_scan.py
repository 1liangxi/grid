"""ETH/SOL ML parameter scan: does hyperparameter choice explain poor precision?

Uses time-series CV (fit on past, evaluate OOS precision per test year) --
NOT training-return selection, to avoid overfitting.  Reports OOS precision
for a grid of HGB hyperparameters.  If ALL combos stay ~30-35%, features are
the limit; if some reach 45%+, parameters were the problem.

Usage:
  python scripts/backtest_eth_param_scan.py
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
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = load_cached(sym)
        btc = load_cached("BTCUSDT")
        idx = set(df["start"]).intersection(btc["start"])
        df = df[df["start"].isin(idx)].reset_index(drop=True)
        btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
        df["btc_rng72"] = btc["rng72"]
        df["btc_er5"] = btc["er5"]
        df["btc_fnd_last"] = btc["fnd_last"]
        df["btc_fnd7"] = btc["fnd7_mean"]
        df["btc_fnd30"] = btc["fnd30_mean"]
        feats = FEATURES + FUND_ALL
        print(f"\n=== {sym}: HGB scan (validated >=10 depl/yr, fixed-grid ret) ===")
        print(f"  base rate (calm): {df.loc[df['year'].isin(TEST_YEARS),'calm'].mean()*100:.0f}%")
        results = []
        for depth in (3, 4, 6):
            for leaf in (10, 20, 50):
                for lr in (0.05, 0.1, 0.2):
                    precs = []
                    deps = []
                    cum = 1.0
                    ok = True
                    for ty in TEST_YEARS:
                        tr = df[df["year"] < ty]
                        te = df[df["year"] == ty]
                        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
                        Xtr = tr[keep].fillna(tr[keep].median())
                        Xte = te[keep].fillna(tr[keep].median())
                        mdl = HistGradientBoostingClassifier(
                            max_iter=300, learning_rate=lr, max_depth=depth,
                            min_samples_leaf=leaf, random_state=0)
                        mdl.fit(Xtr, tr["calm"])
                        p = mdl.predict_proba(Xte)[:, 1]
                        dep = p >= 0.5
                        n_dep = int(dep.sum())
                        deps.append(n_dep)
                        if n_dep < 10:
                            ok = False
                        if n_dep:
                            precs.append(float(te["calm"].to_numpy()[dep].mean()))
                            r = te["ret"].to_numpy()[dep]
                            cum *= (1 + r).prod()
                    if not ok or not precs:
                        continue
                    mean_prec = float(np.mean(precs)) * 100
                    blind = (cum - 1) * 100
                    results.append((depth, leaf, lr, mean_prec, blind,
                                    int(np.mean(deps)), int(min(deps))))
        results.sort(key=lambda x: -x[4])
        print(f"  valid combos (all years >=10 depl): {len(results)}")
        for depth, leaf, lr, prec, blind, avg_dep, min_dep in results[:12]:
            print(f"    depth={depth} leaf={leaf:3d} lr={lr:.2f}: prec={prec:5.1f}% "
                  f"blind={blind:+7.2f}% avg_dep={avg_dep} min_dep={min_dep}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
