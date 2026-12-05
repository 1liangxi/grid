"""Walk-forward idle-window classifier AUC."""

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

from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_identifiability_auc import load_base  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_transition_features import add_transition_features  # noqa: E402
from estimate_active_time import btc_intervals, eth_intervals, sol_intervals  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)
FEATS = [
    "ret5",
    "ret10",
    "er5",
    "er10",
    "pos10",
    "atr_c",
    "rng5",
    "rng72",
    "vol24_sum",
    "vol72_sum",
    "fnd_slope7",
    "fnd7_std",
    "sc_res_z30",
    "dvol_chg7",
    "ret_decay",
    "er_decay",
    "rng_shrink",
    "dir_then_calm",
]


def in_intervals(ts, intervals):
    ms = int(ts.timestamp() * 1000)
    return any(s <= ms <= e for s, e in intervals)


def build_frame(sym):
    df = add_funding_features(load_base(sym), load_funding_series(sym))
    df = add_transition_features(df)
    tf = build_taker_features(sym, df)
    sc = stablecoin_features(df)
    dv = dvol_features(sym).reset_index(drop=True)
    df = pd.concat([df.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
    df["coin"] = sym
    return df


def main() -> None:
    t0 = time.time()
    all_intervals = btc_intervals() + sol_intervals() + eth_intervals()
    frames = []
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = build_frame(sym)
        df["global_idle"] = ~df["start"].apply(lambda s: in_intervals(s, all_intervals))
        frames.append(df)
    data = pd.concat(frames, ignore_index=True)
    print(f"rows={len(data)} idle_rate={data['global_idle'].mean()*100:.1f}%", flush=True)

    p = np.full(len(data), np.nan)
    for ty in TEST_YEARS:
        tr = data[data["year"] < ty]
        te = data[data["year"] == ty]
        keep = [c for c in FEATS if c in tr.columns and tr[c].nunique() > 1]
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["global_idle"].astype(int))
        p[np.flatnonzero((data["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]

    blind = data["year"].isin(TEST_YEARS).to_numpy()
    y = data["global_idle"].to_numpy()[blind].astype(int)
    prob = p[blind]
    ok = np.isfinite(prob)
    auc = roc_auc_score(y[ok], prob[ok])
    k = max(1, int(ok.sum() * 0.20))
    top20 = float(y[ok][np.argsort(prob[ok])[-k:]].mean() * 100)
    print(f"pooled idle classifier: AUC={auc:.3f} top20_precision={top20:.1f}% base={y.mean()*100:.1f}%")

    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        mask = (data["coin"] == sym).to_numpy() & blind & ok
        auc1 = roc_auc_score(y[ok][data.loc[blind & ok, "coin"].to_numpy() == sym],
                            prob[ok][data.loc[blind & ok, "coin"].to_numpy() == sym])
        print(f"  {sym}: AUC={auc1:.3f}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
