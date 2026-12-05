"""Walk-forward validation of new lead-lag / intraday / gas features.

Compares the existing price+funding feature set against the augmented feature
set for BTC, ETH and SOL using the same calm-label, train-selected-threshold,
annual walk-forward protocol.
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

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    THRESHOLDS,
    add_funding_features,
    load_funding_series,
)
from backtest_eth_gas import gas_features  # noqa: E402
from backtest_identifiability_auc import load_base, prepare  # noqa: E402
from backtest_new_features_auc import build_hourly_features, load_1h  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def walk_forward(df: pd.DataFrame, feats: list[str]) -> tuple[np.ndarray, np.ndarray]:
    dep_all = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = make_model()
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = 0.5, -10**9
        for thr in THRESHOLDS:
            p_tr = mdl.predict_proba(Xtr)[:, 1]
            d = overlay(tr, p_tr >= thr)
            c = period_cum(tr, d, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        dep_all[te.index[p >= best_thr]] = True
    return overlay(df, dep_all), dep_all


def metrics(df: pd.DataFrame, dep: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    truem = m & (df["calm"] == 1).to_numpy()
    hit = depm & truem
    n_dep = int(depm.sum())
    n_true = int(truem.sum())
    n_hit = int(hit.sum())
    prec = n_hit / n_dep * 100 if n_dep else 0.0
    cov = n_hit / n_true * 100 if n_true else 0.0
    r = df.loc[depm, "ret"].to_numpy()
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false = df.loc[depm & (df["calm"] == 0).to_numpy(), "ret"].to_numpy()
    false_cum = float((1 + false).prod() - 1) * 100 if len(false) else 0.0
    by = {}
    for ty in TEST_YEARS:
        mm = (df["year"] == ty).to_numpy() & dep
        rr = df.loc[mm, "ret"].to_numpy()
        by[ty] = float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0
    print(
        f"  {label:10s}: cum={cum:+7.2f}% n={n_dep:3d} "
        f"prec={prec:4.0f}% cov={cov:4.0f}% false_ret={false_cum:+7.2f}% "
        f"years={by}"
    )


def main() -> None:
    t0 = time.time()
    btc_base = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    btc_h = load_1h("BTCUSDT")
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        print(f"\n=== {sym} ===", flush=True)
        df = prepare(sym, btc_base)
        hf = build_hourly_features(sym, btc_h).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), hf], axis=1)
        if sym == "ETHUSDT":
            df = pd.concat([df, gas_features(df)], axis=1)
        base_feats = FEATURES + FUND_ALL
        new_feats = base_feats + list(hf.columns)
        if sym == "ETHUSDT":
            new_feats += ["gas_now", "gas_7d", "gas_trend", "gas_std7"]
        dep_base, _ = walk_forward(df, base_feats)
        dep_new, _ = walk_forward(df, new_feats)
        metrics(df, dep_base, "base")
        metrics(df, dep_new, "new")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
