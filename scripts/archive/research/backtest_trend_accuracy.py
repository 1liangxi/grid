"""Is 'identify as trend' more accurate than 'identify as range'?

For each coin: deployed = identified as range; not-deployed = identified as
trend.  Compare precision of both judgments vs ex-post true labels.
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
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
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
        # OOS probs + binary deploy (train-sel)
        p_all = np.full(len(df), np.nan)
        dep_all = np.zeros(len(df), dtype=bool)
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
            best_thr, best_c = None, -10**9
            for thr in THRESHOLDS:
                p_tr = mdl.predict_proba(Xtr)[:, 1]
                d = overlay(tr, p_tr >= thr)
                c = period_cum(tr, d, list(range(2020, ty)))
                if c > best_c:
                    best_thr, best_c = thr, c
            pos = np.flatnonzero((df["year"] == ty).to_numpy())
            p_all[pos] = mdl.predict_proba(Xte)[:, 1]
            dep_all[pos[p_all[pos] >= best_thr]] = True
        dep = overlay(df, dep_all)
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        true_range = df["calm"].to_numpy() == 1
        true_trend = ~true_range
        depm, notm = m & dep, m & (~dep)
        rng_prec = float((depm & true_range).sum() / max(depm.sum(), 1) * 100)
        trend_prec = float((notm & true_trend).sum() / max(notm.sum(), 1) * 100)
        print(f"\n=== {sym} (blind 2023-26) ===")
        print(f"  total={int(m.sum())}  true_range={int((m & true_range).sum())}  "
              f"true_trend={int((m & true_trend).sum())}")
        print(f"  identified as range: {int(depm.sum())}  "
              f"range-precision={rng_prec:.0f}%")
        print(f"  identified as trend: {int(notm.sum())}  "
              f"trend-precision={trend_prec:.0f}%")
        # model probability low-band trend precision
        low = m & (p_all < 0.35)
        if low.sum():
            print(f"  model p<0.35: {int(low.sum())} sessions, "
                  f"trend-rate={float(true_trend[low].mean()*100):.0f}%")
        # default-deploy + exit-on-trend: deploy all, skip when p < exit_thr
        for exit_thr in (0.3, 0.35, 0.4):
            deploy = m & (p_all >= exit_thr)
            r = np.where(deploy, df["ret"].to_numpy(), 0.0)[m]
            cum = float((1 + r).prod() - 1) * 100
            print(f"  default-deploy exit p<{exit_thr}: blind={cum:+7.2f}% "
                  f"deployed={int(deploy.sum())}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
