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
"""Robust walk-forward test for SOL taker features.

The first pass used a hand-picked feature list observed on the blind sample.
This script removes that leakage by selecting taker features only on training
history, for each test year independently.  It also tests a small pre-
registered microstructure set.

Same final framework: ML calm entry + 12h / rng72*1.25 / ER>0.80 kill.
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

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    THRESHOLDS,
)
from backtest_final_compare import load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
BASE_FEATURES = FEATURES + FUND_ALL

PRE5 = [
    "imb72_mean",
    "imb24_std",
    "vol24_z168",
    "ratio24_z168",
    "buy_share72",
]
PRE7 = PRE5 + ["imb24_trend", "vol24_sum"]


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> dict:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    years = {}
    for y in TEST_YEARS:
        idx = (df["year"] == y).to_numpy() & dep
        rr = rets[idx]
        years[y] = round(float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0, 2)
    return {"cum": cum, "false": false_cum, "n": int((dep & m).sum()), "years": years}


def training_auc_features(tr: pd.DataFrame, cols: list[str]) -> list[str]:
    out = []
    y = tr["calm"].to_numpy()
    for c in cols:
        v = tr[c].to_numpy()
        ok = np.isfinite(v)
        if ok.sum() < 30 or np.nanstd(v[ok]) == 0:
            continue
        yf, vf = y[ok], v[ok]
        auc = roc_auc_score(yf, vf)
        auc = max(auc, 1.0 - auc)
        out.append((auc, c))
    out.sort(reverse=True)
    return [c for _, c in out]


def fixed_ml_deploy(
    df: pd.DataFrame,
    feats: list[str],
    random_state: int = 0,
    max_depth: int = 4,
    min_samples_leaf: int = 20,
    max_iter: int = 300,
    learning_rate: float = 0.05,
) -> tuple[np.ndarray, pd.DataFrame]:
    btc = load_cached("BTCUSDT")
    idx = set(df["start"]).intersection(btc["start"])
    df2 = df[df["start"].isin(idx)].reset_index(drop=True)
    b2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
    df2["btc_rng72"] = b2["rng72"]
    df2["btc_er5"] = b2["er5"]
    df2["btc_fnd_last"] = b2["fnd_last"]
    df2["btc_fnd7"] = b2["fnd7_mean"]
    df2["btc_fnd30"] = b2["fnd30_mean"]
    dep_all = np.zeros(len(df2), dtype=bool)
    for ty in TEST_YEARS:
        tr = df2[df2["year"] < ty]
        te = df2[df2["year"] == ty]
        keep = [c for c in feats if tr[c].nunique() > 1]
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=max_iter,
            learning_rate=learning_rate,
            max_depth=max_depth,
            min_samples_leaf=min_samples_leaf,
            random_state=random_state,
        )
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = None, -10**9
        for thr in THRESHOLDS:
            p_tr = mdl.predict_proba(Xtr)[:, 1]
            d = overlay(tr, p_tr >= thr)
            c = period_cum(tr, d, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        dep_all[np.flatnonzero((df2["year"] == ty).to_numpy())[p >= best_thr]] = True
    return overlay(df2, dep_all), df2


def nested_ml_deploy(
    df: pd.DataFrame, taker_cols: list[str], k: int, random_state: int = 0
):
    btc = load_cached("BTCUSDT")
    idx = set(df["start"]).intersection(btc["start"])
    df2 = df[df["start"].isin(idx)].reset_index(drop=True)
    b2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
    df2["btc_rng72"] = b2["rng72"]
    df2["btc_er5"] = b2["er5"]
    df2["btc_fnd_last"] = b2["fnd_last"]
    df2["btc_fnd7"] = b2["fnd7_mean"]
    df2["btc_fnd30"] = b2["fnd30_mean"]
    dep_all = np.zeros(len(df2), dtype=bool)
    chosen_by_year = {}
    for ty in TEST_YEARS:
        tr = df2[df2["year"] < ty]
        te = df2[df2["year"] == ty]
        chosen = training_auc_features(tr, taker_cols)[:k]
        chosen_by_year[ty] = chosen
        feats = BASE_FEATURES + chosen
        keep = [c for c in feats if tr[c].nunique() > 1]
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=20,
            random_state=random_state,
        )
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = None, -10**9
        for thr in THRESHOLDS:
            p_tr = mdl.predict_proba(Xtr)[:, 1]
            d = overlay(tr, p_tr >= thr)
            c = period_cum(tr, d, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        dep_all[np.flatnonzero((df2["year"] == ty).to_numpy())[p >= best_thr]] = True
    return overlay(df2, dep_all), df2, chosen_by_year


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sol = pd.concat([sol, tf], axis=1)
    taker_cols = list(tf.columns)

    print("=== SOL robust nested taker validation ===", flush=True)
    for label, feats in (
        ("base", BASE_FEATURES),
        ("base+PRE5", BASE_FEATURES + PRE5),
        ("base+PRE7", BASE_FEATURES + PRE7),
        ("base+taker_all", BASE_FEATURES + taker_cols),
    ):
        dep, df = fixed_ml_deploy(sol, feats)
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        print(
            f"  {label:16s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )

    for k in (3, 5, 7, 10):
        dep, df, chosen = nested_ml_deploy(sol, taker_cols, k)
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        print(
            f"  nested_k={k:2d}     : cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )
        print("    chosen by year:", {y: c for y, c in chosen.items()}, flush=True)

    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
