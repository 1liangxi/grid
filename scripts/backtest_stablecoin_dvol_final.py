"""Final framework test for stablecoin flow/reserve and Deribit DVOL."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_final_framework import BASE_FEATURES, sol_ml_general  # noqa: E402

TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
SOL_TOP = ["dvol_ratio", "sc_reserve", "dvol_spread"]
ETH_TOP = ["dvol_level", "sc_net_z30", "sc_netflow"]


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


def rolling_quantile(df: pd.DataFrame, col: str) -> pd.Series:
    return df[col].rolling(52, min_periods=20).rank(pct=True).shift(1)


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")

    # ---- SOL ----
    print("=== SOL: stablecoin/DVOL added to ML entry ===", flush=True)
    sol = prepare("SOLUSDT", btc)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    tf = build_taker_features("SOLUSDT", sol)
    sol = pd.concat(
        [sol.reset_index(drop=True), sc.reset_index(drop=True), dv, tf.reset_index(drop=True)],
        axis=1,
    )
    new_cols = list(sc.columns) + list(dv.columns)
    variants = [
        ("base", []),
        ("base+new_all", new_cols),
        ("base+new_top", SOL_TOP),
        ("C7", TAKER_C7),
        ("C7+new_top", TAKER_C7 + SOL_TOP),
        ("C7+new_all", TAKER_C7 + new_cols),
    ]
    for label, extra in variants:
        if label.startswith("C7"):
            feats = BASE_FEATURES + TAKER_C7 + extra
        else:
            feats = BASE_FEATURES + extra
        dep, df = sol_ml_general(sol, feats)
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        print(
            f"  {label:16s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )

    # ---- ETH ----
    print("\n=== ETH: current cross entry + stablecoin/DVOL filters ===", flush=True)
    eth = prepare("ETHUSDT", btc)
    sc = stablecoin_features(eth)
    dv = dvol_features("ETHUSDT").reset_index(drop=True)
    eth = pd.concat([eth.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
    cur_dep, eth_df = eth_cross_deploy(eth)
    cur_dep = cur_dep & (eth_df["pos10"] <= 0.90).to_numpy()
    rets0 = early_returns_for_params(eth_df, cur_dep, "ETHUSDT", 8, 1.25, 0.75)
    m0 = metrics(eth_df, cur_dep, rets0)
    print(
        f"  {'current':16s}: cum={m0['cum']:+7.2f}% false={m0['false']:+7.2f}% "
        f"n={m0['n']} years={m0['years']}",
        flush=True,
    )

    # Direction from training only; use simple high/low quartile filters.
    train = eth_df[eth_df["year"] < 2023]
    for c in ETH_TOP:
        finite = train[[c, "calm"]].dropna()
        if finite.empty or finite[c].nunique() < 5:
            continue
        corr = finite[c].corr(finite["calm"])
        q = rolling_quantile(eth_df, c)
        for tag, keep in (("low25", q <= 0.25), ("high25", q >= 0.75)):
            dep = cur_dep & keep.to_numpy()
            if dep.sum() == 0:
                continue
            rets = early_returns_for_params(eth_df, dep, "ETHUSDT", 8, 1.25, 0.75)
            m = metrics(eth_df, dep, rets)
            print(
                f"  {c:16s} {tag:5s}: cum={m['cum']:+7.2f}% "
                f"false={m['false']:+7.2f}% n={m['n']} years={m['years']}",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
