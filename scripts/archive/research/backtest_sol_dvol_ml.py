"""SOL 3d ML + DVOL (implied vol) features.

DVOL = 30d implied vol index (market's expectation of future vol).  Low DVOL
should predict calm sessions.  Never tested as a 3d ML feature before (only as
a weekly rule filter, which failed).  Features: level at session start, 7d
change, trailing 52w percentile.

Usage:
  python scripts/backtest_sol_dvol_ml.py
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
from datetime import timedelta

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


def dvol_features(df: pd.DataFrame) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    rows = conn.execute(
        "SELECT ts_utc, close FROM dvol WHERE currency='BTC' ORDER BY ts_utc").fetchall()
    conn.close()
    s = pd.Series([r[1] for r in rows],
                  index=pd.to_datetime([r[0] for r in rows], unit="ms", utc=True))
    s = s[~s.index.duplicated(keep="last")].sort_index()
    pct = s.rolling(365, min_periods=90).rank(pct=True)
    chg7 = s - s.shift(7)
    out = []
    for st in df["start"]:
        st_utc = st.tz_convert("UTC") - timedelta(hours=1)
        v = float(s.asof(st_utc)) if not np.isnan(s.asof(st_utc)) else np.nan
        p = float(pct.asof(st_utc)) if not np.isnan(pct.asof(st_utc)) else np.nan
        c = float(chg7.asof(st_utc)) if not np.isnan(chg7.asof(st_utc)) else np.nan
        out.append((v, p, c))
    return pd.DataFrame(out, columns=["dvol", "dvol_pct", "dvol_chg7"])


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
    sol = pd.concat([sol, dvol_features(sol)], axis=1)
    have = sol["dvol"].notna()
    print(f"DVOL coverage: {int(have.sum())}/{len(sol)} "
          f"(start {sol.loc[have,'start'].min().strftime('%Y-%m')})")

    DVOL = ["dvol", "dvol_pct", "dvol_chg7"]
    sets = {
        "price+fund": FEATURES + FUND_ALL,
        "price+fund+dvol": FEATURES + FUND_ALL + DVOL,
        "price+dvol": FEATURES + DVOL,
        "dvol only": DVOL,
    }
    print("\n=== SOL walk-forward (blind 2023-2026) ===")
    for label, feats in sets.items():
        dep_all = np.zeros(len(sol), dtype=bool)
        precs = []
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
            deploy = p >= best_thr
            dep_all[np.flatnonzero((sol["year"] == ty).to_numpy())[deploy]] = True
            precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(sol, dep_all)
        cum = period_cum(sol, dep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            m = (sol["year"] == ty).to_numpy() & dep
            r = np.where(m, sol["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  {label:16s}: cum={cum:+.2f}% n={int(dep.sum())} "
              f"prec={np.nanmean(precs)*100:.0f}% 2023={by[0]:+.1f}% 2024={by[1]:+.1f}% "
              f"2025={by[2]:+.1f}% 2026={by[3]:+.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
