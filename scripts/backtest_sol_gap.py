"""SOL gap anatomy: caught calm vs missed calm vs polluted trend (blind OOS).

Questions:
  1. How many of the 131 blind-period calm sessions does the ML catch?
  2. Are missed calm sessions feature-indistinguishable from trend (info limit)
     or do they have a pattern the model failed to learn (headroom)?
  3. Threshold sweep: is +12.1% (train-selected thr) suboptimal vs fixed thr?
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
    sol = load_cached("SOLUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(sol["start"]).intersection(btc["start"])
    sol = sol[sol["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    sol["btc_rng72"] = btc["rng72"]
    sol["btc_er5"] = btc["er5"]
    sol["btc_fnd_last"] = btc["fnd_last"]
    sol["btc_fnd7"] = btc["fnd7_mean"]
    sol["btc_fnd30"] = btc["fnd30_mean"]
    feats = FEATURES + FUND_ALL

    # collect OOS probs, deploy via train-selected threshold
    oos_prob = np.full(len(sol), np.nan)
    dep_all = np.zeros(len(sol), dtype=bool)
    for ty in TEST_YEARS:
        tr = sol[sol["year"] < ty]
        te = sol[sol["year"] == ty]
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
        pos = np.flatnonzero((sol["year"] == ty).to_numpy())
        oos_prob[pos] = p
        dep_all[pos[p >= best_thr]] = True
    dep = overlay(sol, dep_all)

    blind = sol[sol["year"].isin(TEST_YEARS)].copy()
    bdep = dep[sol["year"].isin(TEST_YEARS)]
    bprob = oos_prob[sol["year"].isin(TEST_YEARS)]
    calm = blind["calm"].to_numpy() == 1
    caught = bdep & calm
    missed = (~bdep) & calm
    poll = bdep & (~calm)
    print(f"blind calm sessions: {int(calm.sum())}  "
          f"caught={int(caught.sum())} missed={int(missed.sum())}  "
          f"polluted={int(poll.sum())}")
    print(f"coverage={int(caught.sum())/int(calm.sum())*100:.0f}%  "
          f"precision={int(caught.sum())/(int(caught.sum())+int(poll.sum()))*100:.0f}%")

    # feature contrast: caught vs missed calm vs polluted trend
    feats_show = ["rng72", "er5", "er10", "atr_c", "fnd7_mean", "fnd7_std",
                  "btc_fnd7", "fnd7_abs", "rng10", "vol20"]
    print("\n=== feature means (blind OOS) ===")
    groups = {"caught calm": caught, "missed calm": missed, "polluted trend": poll}
    for gname, m in groups.items():
        vals = blind.loc[m, feats_show].mean()
        print(f"  {gname:14s}: " + "  ".join(f"{c}={v:+.3f}" for c, v in vals.items()))
    # probability of missed calm vs caught calm
    print(f"\nmean model prob: caught={bprob[caught].mean():.3f} "
          f"missed={bprob[missed].mean():.3f} polluted={bprob[poll].mean():.3f}")

    # fixed-threshold sweep (walk-forward, overlay)
    print("\n=== fixed-threshold walk-forward ===")
    for fthr in (0.50, 0.55, 0.60, 0.65, 0.70, 0.75):
        fd = np.zeros(len(sol), dtype=bool)
        for ty in TEST_YEARS:
            m = sol["year"] == ty
            fd[np.flatnonzero(m.to_numpy())[oos_prob[m.to_numpy()] >= fthr]] = True
        fdep = overlay(sol, fd)
        cum = period_cum(sol, fdep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            mm = (sol["year"] == ty).to_numpy() & fdep
            r = np.where(mm, sol["ret"].to_numpy(), 0.0)[mm]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  thr={fthr:.2f}: cum={cum:+7.2f}% n={int(fdep.sum()):3d} "
              f"2023={by[0]:+6.1f}% 2024={by[1]:+6.1f}% "
              f"2025={by[2]:+6.1f}% 2026={by[3]:+6.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
