# --- LOAD-BEARING despite the name ------------------------------
# Imported at MODULE IMPORT TIME by `live_trading/sol_model.py`.
# Removing, renaming or moving this file breaks the live engine, not just
# a research script: the import sits at the top of the importing module,
# unconditionally, after `scripts/` is added to `sys.path`. The name says
# 'backtest' because that is how it started, not because that is all it is.
#
# Declared in `scripts/check_doc_truth.py` (LIVE_SURFACE_IMPORTS and
# DYNAMIC_REQUIREMENTS); a new cross-boundary import fails CI.
# --------------------------------------------------------------
"""Identifiability diagnostic: out-of-sample AUC for calm and profit labels.

This is not a strategy test.  It measures whether current causal features
contain any out-of-sample signal for the two labels:
  calm   = next 3d range/ER below own median
  profit = next 3d grid return > 0

AUC near 0.5 means current features are close to useless for that label.
AUC meaningfully above 0.5 means there is signal and our deployment model is
the bottleneck.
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
from sklearn.metrics import roc_auc_score  # noqa: E402

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    add_funding_features,
    build_dataset_cached,
    load_funding_series,
)

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_base(symbol: str) -> pd.DataFrame:
    return build_dataset_cached(symbol)


def prepare(symbol: str, btc: pd.DataFrame) -> pd.DataFrame:
    df = add_funding_features(load_base(symbol), load_funding_series(symbol))
    if symbol == "BTCUSDT":
        df["btc_rng72"] = df["rng72"]
        df["btc_er5"] = df["er5"]
        df["btc_fnd_last"] = df["fnd_last"]
        df["btc_fnd7"] = df["fnd7_mean"]
        df["btc_fnd30"] = df["fnd30_mean"]
        return df
    btc_map = {
        s: (r, e, fl, f7, f30)
        for s, r, e, fl, f7, f30 in zip(
            btc["start"],
            btc["rng72"],
            btc["er5"],
            btc["fnd_last"],
            btc["fnd7_mean"],
            btc["fnd30_mean"],
        )
    }
    vals = [btc_map.get(s, (np.nan,) * 5) for s in df["start"]]
    df["btc_rng72"] = [v[0] for v in vals]
    df["btc_er5"] = [v[1] for v in vals]
    df["btc_fnd_last"] = [v[2] for v in vals]
    df["btc_fnd7"] = [v[3] for v in vals]
    df["btc_fnd30"] = [v[4] for v in vals]
    return df


def oos_probs(df: pd.DataFrame, feats: list[str], label: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    p = np.full(len(df), np.nan)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=20,
            random_state=0,
        )
        mdl.fit(Xtr, tr[label])
        p[np.flatnonzero((df["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]
    blind = df["year"].isin(TEST_YEARS).to_numpy()
    return p[blind], df[label].to_numpy()[blind], blind


def main() -> None:
    t0 = time.time()
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    feats = FEATURES + FUND_ALL
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        print(f"\n=== {sym} ===", flush=True)
        for label in ("calm", "profit"):
            p, y, _ = oos_probs(df, feats, label)
            auc = roc_auc_score(y, p)
            k = max(1, int(len(p) * 0.20))
            idx = np.argsort(p)[-k:]
            top_prec = float(y[idx].mean() * 100)
            base = float(y.mean() * 100)
            print(
                f"  {label:6s}: AUC={auc:.3f} base={base:.0f}% "
                f"top20%_prec={top_prec:.0f}% (n={len(p)})",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
