"""Direct profit ML entry vs current calm/cross entries."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, metrics  # noqa: E402

TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
NEW_TOP = ["dvol_ratio", "sc_reserve", "dvol_spread"]
ETH_TAKER_TOP = [
    "imb72_mean",
    "ratio72_mean",
    "vol6_sum",
    "imb6_accel",
    "imb6_trend",
    "ratio6_std",
    "imb6_std",
    "vol24_sum",
]
ETH_SC_DVOL_TOP = ["dvol_level", "sc_net_z30", "sc_netflow"]


def profit_ml_deploy(df: pd.DataFrame, feats: list[str]):
    btc = load_cached("BTCUSDT")
    idx = set(df["start"]).intersection(btc["start"])
    df2 = df[df["start"].isin(idx)].reset_index(drop=True)
    b2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
    df2["btc_rng72"] = b2["rng72"]
    df2["btc_er5"] = b2["er5"]
    df2["btc_fnd_last"] = b2["fnd_last"]
    df2["btc_fnd7"] = b2["fnd7_mean"]
    df2["btc_fnd30"] = b2["fnd30_mean"]
    df2["profit"] = (df2["ret"] > 0).astype(int)
    dep_all = np.zeros(len(df2), dtype=bool)
    for ty in TEST_YEARS:
        tr = df2[df2["year"] < ty]
        te = df2[df2["year"] == ty]
        keep = [c for c in feats if tr[c].nunique() > 1]
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=20,
            random_state=0,
        )
        mdl.fit(Xtr, tr["profit"])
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


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")

    print("=== SOL ===", flush=True)
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat([sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
    dep, df = profit_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + NEW_TOP)
    rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
    m = metrics(df, dep, rets)
    print(
        f"profit_ml C7+NEW_TOP: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
        f"n={m['n']} years={m['years']}",
        flush=True,
    )

    print("\n=== ETH ===", flush=True)
    eth = prepare("ETHUSDT", btc)
    tf = build_taker_features("ETHUSDT", eth)
    sc = stablecoin_features(eth)
    dv = dvol_features("ETHUSDT").reset_index(drop=True)
    eth = pd.concat([eth.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
    dep, df = profit_ml_deploy(eth, BASE_FEATURES + ETH_TAKER_TOP + ETH_SC_DVOL_TOP)
    rets = early_returns_for_params(df, dep, "ETHUSDT", 8, 1.25, 0.70)
    m = metrics(df, dep, rets)
    print(
        f"profit_ml taker+sc/dvol: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
        f"n={m['n']} years={m['years']}",
        flush=True,
    )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
