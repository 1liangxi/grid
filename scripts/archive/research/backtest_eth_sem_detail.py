"""ETH semantic-features ML: why is precision 41% but return negative?"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402
from backtest_range_features import range_semantic_features, load_1h  # noqa: E402


def main() -> None:
    t0 = time.time()
    sym = "ETHUSDT"
    df = add_funding_features(pickle.load(open(os.path.join(ROOT, "output", "dataset_cache",
                                                            f"{sym}.pkl"), "rb")),
                              load_funding_series(sym))
    df = df.sort_values("start").reset_index(drop=True)
    h = load_1h(sym)
    rf = range_semantic_features(df, h)
    df = pd.concat([df, rf], axis=1)
    SEM = ["ch_width", "ch_slope", "ch_pos", "n_cross", "n_touch_hi", "n_touch_lo", "mean_dev"]

    # OOS probs with sem-only features
    oos_prob = np.full(len(df), np.nan)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in SEM if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["calm"])
        oos_prob[np.flatnonzero((df["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]

    dep_raw = oos_prob >= 0.5
    dep = overlay(df, dep_raw)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep
    dep_df = df.loc[m]
    print(f"deployed: {int(dep.sum())} (raw {int(dep_raw.sum())})")
    print(f"calm rate: {dep_df['calm'].mean()*100:.0f}%")
    print(f"avg ret: {dep_df['ret'].mean()*100:+.3f}%")
    print(f"calm avg: {dep_df.loc[dep_df['calm']==1,'ret'].mean()*100:+.3f}%  "
          f"trend avg: {dep_df.loc[dep_df['calm']==0,'ret'].mean()*100:+.3f}%")
    print(f"cum: {period_cum(df, dep, TEST_YEARS):+.2f}%")
    print("\nworst deployed sessions:")
    print(dep_df.nsmallest(6, "ret")[["start", "ret", "calm", "ch_width", "ch_pos", "n_cross"]].to_string())
    print("\nper-year:")
    for ty in TEST_YEARS:
        mm = (df["year"] == ty).to_numpy() & dep
        r = df.loc[mm, "ret"].to_numpy()
        c = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        prec = float(df.loc[mm, "calm"].mean() * 100) if mm.sum() else 0.0
        print(f"  {ty}: n={int(mm.sum())} prec={prec:.0f}% cum={c:+.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
