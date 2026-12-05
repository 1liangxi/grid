"""ETH ML calm entry + new data, with the current fixed early-stop rule."""

from __future__ import annotations

import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy, metrics  # noqa: E402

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
SC_DVOL_TOP = ["dvol_level", "sc_net_z30", "sc_netflow"]


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    eth = prepare("ETHUSDT", btc)
    tf = build_taker_features("ETHUSDT", eth)
    sc = stablecoin_features(eth)
    dv = dvol_features("ETHUSDT").reset_index(drop=True)
    eth = pd.concat(
        [eth.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv],
        axis=1,
    )
    taker_all = list(tf.columns)
    sc_dvol_all = list(sc.columns) + list(dv.columns)
    variants = [
        ("base", []),
        ("base+taker_all", taker_all),
        ("base+taker_top", ETH_TAKER_TOP),
        ("base+sc_dvol_top", SC_DVOL_TOP),
        ("base+taker_top+sc_dvol_top", ETH_TAKER_TOP + SC_DVOL_TOP),
        ("base+all", taker_all + sc_dvol_all),
    ]
    print("=== ETH ML entry + fixed early stop ===", flush=True)
    for label, extra in variants:
        dep, df = fixed_ml_deploy(eth, BASE_FEATURES + extra)
        rets = early_returns_for_params(df, dep, "ETHUSDT", 8, 1.25, 0.75)
        m = metrics(df, dep, rets)
        print(
            f"  {label:26s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
