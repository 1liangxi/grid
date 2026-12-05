"""Experiment 1: calm label vs profit label vs top-N return ranking.

For SOL and ETH, on the existing 3-day session framework with price + funding
features, compare:
  * calm label model with train-selected threshold
  * profit label (ret > 0) with train-selected threshold
  * top-N deployment by predicted profit probability

This tests whether the current calm label is the real bottleneck.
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

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    THRESHOLDS,
    add_funding_features,
    load_funding_series,
)

CACHE = os.path.join(ROOT, "output", "dataset_cache")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_base(symbol: str) -> pd.DataFrame:
    with open(os.path.join(CACHE, f"{symbol}.pkl"), "rb") as f:
        return pickle.load(f)


def prepare(symbol: str, btc: pd.DataFrame) -> pd.DataFrame:
    df = add_funding_features(load_base(symbol), load_funding_series(symbol))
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


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def walk_threshold(df: pd.DataFrame, feats: list[str], label: str) -> np.ndarray:
    dep_all = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = make_model()
        mdl.fit(Xtr, tr[label])
        best_thr, best_c = 0.5, -10**9
        for thr in THRESHOLDS:
            p_tr = mdl.predict_proba(Xtr)[:, 1]
            d = overlay(tr, p_tr >= thr)
            c = period_cum(tr, d, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        deploy = p >= best_thr
        dep_all[te.index[deploy]] = True
    return overlay(df, dep_all)


def walk_top_n(df: pd.DataFrame, feats: list[str], frac: float) -> np.ndarray:
    dep_all = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = make_model()
        mdl.fit(Xtr, tr["profit"])
        p = mdl.predict_proba(Xte)[:, 1]
        k = max(1, int(len(te) * frac))
        idx = te.index[np.argsort(p)[-k:]]
        dep_all[idx] = True
    return overlay(df, dep_all)


def metrics(df: pd.DataFrame, dep: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    ret = df.loc[depm, "ret"].to_numpy()
    cum = float((1 + ret).prod() - 1) * 100 if len(ret) else 0.0
    win = float((df.loc[depm, "ret"] > 0).mean() * 100) if len(ret) else np.nan
    calm = float(df.loc[depm, "calm"].mean() * 100) if len(ret) else np.nan
    false = df.loc[depm & (df["calm"] == 0), "ret"].to_numpy()
    false_cum = float((1 + false).prod() - 1) * 100 if len(false) else 0.0
    print(
        f"  {label:22s}: cum={cum:+7.2f}% n={int(depm.sum()):3d} "
        f"win={win:4.0f}% calm_prec={calm:4.0f}% false_ret={false_cum:+7.2f}%",
        flush=True,
    )


def main() -> None:
    t0 = time.time()
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        feats = FEATURES + FUND_ALL
        print(f"\n=== {sym} ===", flush=True)
        calm_dep = walk_threshold(df, feats, "calm")
        profit_dep = walk_threshold(df, feats, "profit")
        metrics(df, calm_dep, "calm label")
        metrics(df, profit_dep, "profit label")
        for frac in (0.20, 0.30, 0.40):
            top_dep = walk_top_n(df, feats, frac)
            metrics(df, top_dep, f"top {frac:.0%} by profit")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
