"""Final test for ETH exchange supply features."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_eth_exchange_supply_auc import supply_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy, metrics  # noqa: E402


def rolling_quantile(df, col):
    return df[col].rolling(52, min_periods=20).rank(pct=True).shift(1)


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    eth = prepare("ETHUSDT", btc)
    sf = supply_features(eth).reset_index(drop=True)
    eth = pd.concat([eth.reset_index(drop=True), sf], axis=1)
    top_cols = ["eth_ex_flow", "eth_ex_supply", "eth_ex_flow30"]

    cur_dep, eth_df = eth_cross_deploy(eth)
    cur_dep = cur_dep & (eth_df["pos10"] <= 0.90).to_numpy()
    rets0 = early_returns_for_params(eth_df, cur_dep, "ETHUSDT", 8, 1.25, 0.70)
    m0 = metrics(eth_df, cur_dep, rets0)
    print(
        f"current: cum={m0['cum']:+7.2f}% false={m0['false']:+7.2f}% "
        f"n={m0['n']} years={m0['years']}",
        flush=True,
    )

    train = eth_df[eth_df["year"] < 2023]
    for c in top_cols:
        finite = train[[c, "calm"]].dropna()
        if finite.empty or finite[c].nunique() < 5:
            continue
        corr = finite[c].corr(finite["calm"])
        q = rolling_quantile(eth_df, c)
        for tag, keep in (("low25", q <= 0.25), ("high25", q >= 0.75)):
            dep = cur_dep & keep.to_numpy()
            if dep.sum() == 0:
                continue
            rets = early_returns_for_params(eth_df, dep, "ETHUSDT", 8, 1.25, 0.70)
            m = metrics(eth_df, dep, rets)
            print(
                f"{c:16s} {tag:5s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
                f"n={m['n']} years={m['years']}",
                flush=True,
            )

    # ML entry with supply features
    dep_ml, ml_df = fixed_ml_deploy(eth, BASE_FEATURES + top_cols)
    rets_ml = early_returns_for_params(ml_df, dep_ml, "ETHUSDT", 8, 1.25, 0.70)
    m_ml = metrics(ml_df, dep_ml, rets_ml)
    print(
        f"ML+supply: cum={m_ml['cum']:+7.2f}% false={m_ml['false']:+7.2f}% "
        f"n={m_ml['n']} years={m_ml['years']}",
        flush=True,
    )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
