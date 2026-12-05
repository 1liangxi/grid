"""ML calm/range classifier v2: hyperparameter grid + objective-aligned targets.

Addresses "the ML idea may be right but training params were wrong":
  - targets: 'calm' (range/ER below medians, class-balanced) and 'profit'
    (next-session grid return > 0) - the model learns what we actually trade
  - hyperparameters: small pre-registered grid (4 combos)
  - walk-forward: per test year, select (target, hp, threshold) on training by
    grid return, blind-test the year
  - richer features: +rng15/er15/ret7/ret20/btc_absret (~23 total)

Usage:
  python scripts/backtest_calm_ml2.py
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import build_dataset, overlay, period_cum, FEATURES  # noqa: E402

THRESHOLDS = (0.5, 0.6, 0.7)
TEST_YEARS = (2023, 2024, 2025, 2026)
HPS = [
    dict(max_iter=300, learning_rate=0.05, max_depth=3, min_samples_leaf=20),
    dict(max_iter=300, learning_rate=0.05, max_depth=6, min_samples_leaf=10),
    dict(max_iter=500, learning_rate=0.1, max_depth=6, min_samples_leaf=5),
    dict(max_iter=800, learning_rate=0.15, max_depth=10, min_samples_leaf=2),
]

def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    all_df = {}
    for sym in symbols:
        print(f"building {sym} dataset ...", flush=True)
        all_df[sym] = build_dataset(sym)
        df = all_df[sym]
        df["profit"] = (df["ret"] > 0).astype(int)
    # cross-coin BTC features
    btc = all_df["BTCUSDT"]
    btc_map = {s: (rng, er) for s, rng, er in zip(btc["start"], btc["rng72"], btc["er5"])}
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = all_df[sym]
        df["btc_rng72"] = [btc_map.get(s, (np.nan, np.nan))[0] for s in df["start"]]
        df["btc_er5"] = [btc_map.get(s, (np.nan, np.nan))[1] for s in df["start"]]
    all_df["BTCUSDT"]["btc_rng72"] = all_df["BTCUSDT"]["rng72"]
    all_df["BTCUSDT"]["btc_er5"] = all_df["BTCUSDT"]["er5"]

    for sym in symbols:
        df = all_df[sym]
        print(f"\n=== {sym}：ML v2（超参网格 + 双目标） ===")
        best_ret = pd.Series(0.0, index=df.index)
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            te = df[df["year"] == ty]
            best, best_c = None, -10**9
            for target in ("calm", "profit"):
                ytr = tr[target].to_numpy()
                for hp in HPS:
                    for thr in THRESHOLDS:
                        mdl = HistGradientBoostingClassifier(
                            random_state=0, class_weight="balanced" if target == "calm" else None,
                            **hp)
                        Xtr = tr[FEATURES].fillna(tr[FEATURES].median())
                        mdl.fit(Xtr, ytr)
                        p = mdl.predict_proba(Xtr)[:, 1]
                        dep = overlay(tr, p >= thr)
                        c = period_cum(tr, dep, list(range(2020, ty)))
                        if c > best_c:
                            best, best_c = (target, hp, thr), c
            target, hp, thr = best
            Xtr = tr[FEATURES].fillna(tr[FEATURES].median())
            Xte = te[FEATURES].fillna(tr[FEATURES].median())
            mdl = HistGradientBoostingClassifier(
                random_state=0, class_weight="balanced" if target == "calm" else None, **hp)
            mdl.fit(Xtr, tr[target].to_numpy())
            p = mdl.predict_proba(Xte)[:, 1]
            dep_te = p >= thr
            idx = te.index[dep_te]
            r = np.zeros(len(te))
            r[dep_te] = te.loc[idx, "ret"].to_numpy()
            best_ret.iloc[np.flatnonzero(te.index.isin(idx))] = r[dep_te]
            prec = float(te.loc[idx, "calm"].mean()) if idx.any() else np.nan
            print(f"  {ty}: 目标={target} depth={hp['max_depth']} lr={hp['learning_rate']} "
                  f"thr={thr} (训练 {best_c:+.2f}%) -> 盲测 "
                  f"{period_cum(te, dep_te, [ty]):+.2f}% | P(平静|部署)={prec*100:.0f}%", flush=True)
        blind = 1.0
        for ty in TEST_YEARS:
            m = df["year"] == ty
            r = best_ret.iloc[np.flatnonzero(m)].to_numpy()
            blind *= 1 + float((1 + r).prod() - 1)
        print(f"  {sym} ML v2 盲测累计（2023-2026）: {(blind-1)*100:+.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
