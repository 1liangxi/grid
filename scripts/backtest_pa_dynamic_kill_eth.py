"""ETH: combined partial+price-action dynamic kill vs new fixed rule."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_intraday_partial_auc import partial_features_for_symbol  # noqa: E402
from backtest_ml_dynamic_kill_optimized import (  # noqa: E402
    HORIZONS,
    apply_kill,
    compound,
    precompute_kill_returns,
    precompute_probs,
)
from backtest_price_action_features_auc import partial_features as pa_partial_features  # noqa: E402


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    sym = "ETHUSDT"
    df = prepare(sym, btc)
    dep, _ = eth_cross_deploy(df)

    base_partial = partial_features_for_symbol(sym, HORIZONS)
    pa = pa_partial_features(sym, HORIZONS)
    merged = base_partial.copy()
    for hh in HORIZONS:
        paf = pa[hh].reset_index(drop=True)
        paf.columns = [f"p{hh}_pa_{c}" for c in paf.columns]
        merged = pd.concat([merged.reset_index(drop=True), paf], axis=1)

    fixed_new = early_returns_for_params(df, dep, sym, 8, 1.25, 0.75)
    m_test = np.isin(df["year"].to_numpy(), TEST_YEARS)
    test_idx = df.index[dep & m_test]
    print(f"ETH fixed new: {compound(fixed_new, test_idx):+.2f}%", flush=True)

    kill_rets = precompute_kill_returns(df, sym)
    probs = precompute_probs(df, merged)

    schedules = [(12,), (24,), (12, 24), (6, 12, 24)]
    thresholds = np.arange(0.35, 0.70, 0.05)
    yearly = {}
    for ty in TEST_YEARS:
        train_idx = np.flatnonzero((df["year"] < ty).to_numpy())
        best = None
        best_c = -10**9
        for schedule in schedules:
            for threshold in thresholds:
                rets = apply_kill(schedule, threshold, kill_rets, probs, df["ret"].to_numpy())
                c = compound(rets, train_idx)
                if c > best_c:
                    best_c = c
                    best = (schedule, threshold)
        test_year_idx = np.flatnonzero((df["year"] == ty).to_numpy() & dep)
        rets = apply_kill(best[0], best[1], kill_rets, probs, df["ret"].to_numpy())
        yr = compound(rets, test_year_idx)
        yearly[ty] = (best, best_c, yr)
        print(f"  test {ty}: chose {best} (train={best_c:+.2f}%) -> {yr:+.2f}%")
    dyn_cum = 1.0
    for _, (_, _, yr) in yearly.items():
        dyn_cum *= 1 + yr / 100
    print(
        f"ETH dynamic combined cumulative: {(dyn_cum-1)*100:+.2f}% "
        f"vs fixed new {compound(fixed_new, test_idx):+.2f}%"
    )
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
