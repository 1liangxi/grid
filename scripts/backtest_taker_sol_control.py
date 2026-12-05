"""Control test for SOL taker features.

If adding unrelated random columns to the same ML walk-forward produces a
similar lift, the apparent taker gain is model/feature-count noise rather than
real predictive signal.
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_final_compare import load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy, metrics  # noqa: E402


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sol = pd.concat([sol, tf], axis=1)
    taker_cols = list(tf.columns)

    # Permute each actual taker column across sessions, preserving marginals but
    # destroying any causal link.
    rng = np.random.default_rng(12345)
    perm = sol.copy()
    for c in taker_cols:
        vals = perm[c].to_numpy().copy()
        rng.shuffle(vals)
        perm[c] = vals

    # Random Gaussian columns with the same number of features as the full set.
    noise = sol.copy()
    for i in range(len(taker_cols)):
        noise[f"noise_{i}"] = rng.normal(size=len(sol))
    noise_cols = [f"noise_{i}" for i in range(len(taker_cols))]

    variants = [
        ("base", sol, BASE_FEATURES),
        ("base+taker_all", sol, BASE_FEATURES + taker_cols),
        ("base+permuted_taker", perm, BASE_FEATURES + taker_cols),
        ("base+random_noise", noise, BASE_FEATURES + noise_cols),
    ]
    for label, data, feats in variants:
        dep, df = fixed_ml_deploy(data, feats)
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        print(
            f"  {label:20s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
