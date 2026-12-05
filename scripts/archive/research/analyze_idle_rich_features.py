"""Rich feature anatomy of global idle periods."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_identifiability_auc import load_base  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_transition_features import add_transition_features  # noqa: E402
from estimate_active_time import btc_intervals, eth_intervals, sol_intervals  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)


def in_intervals(ts, intervals):
    ms = int(ts.timestamp() * 1000)
    return any(s <= ms <= e for s, e in intervals)


def main() -> None:
    t0 = time.time()
    all_intervals = btc_intervals() + sol_intervals() + eth_intervals()
    effects = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = add_funding_features(load_base(sym), load_funding_series(sym))
        df = add_transition_features(df)
        tf = build_taker_features(sym, df)
        sc = stablecoin_features(df)
        dv = dvol_features(sym).reset_index(drop=True)
        df = pd.concat(
            [df.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv],
            axis=1,
        )
        df["global_idle"] = ~df["start"].apply(lambda s: in_intervals(s, all_intervals))
        df = df[df["year"].isin(TEST_YEARS)]
        idle = df[df["global_idle"]]
        active = df[~df["global_idle"]]
        for c in df.columns:
            if c in ("start", "year", "calm", "global_idle", "stopped", "sess_rng", "sess_er", "close", "ret"):
                continue
            if not pd.api.types.is_numeric_dtype(df[c]):
                continue
            a = idle[c].dropna()
            b = active[c].dropna()
            if len(a) < 10 or len(b) < 10 or b.std() == 0:
                continue
            eff = (a.mean() - b.mean()) / ((a.std() + b.std()) / 2)
            effects.setdefault(c, []).append(eff)

    rows = []
    for c, vals in effects.items():
        if len(vals) < 3:
            continue
        arr = np.array(vals)
        rows.append(
            {
                "feature": c,
                "btc_eff": vals[0],
                "eth_eff": vals[1],
                "sol_eff": vals[2],
                "mean_eff": arr.mean(),
                "sign_agree": int((arr > 0).all() or (arr < 0).all()),
            }
        )
    table = pd.DataFrame(rows).sort_values("mean_eff", key=lambda s: s.abs(), ascending=False)
    print("=== common idle-feature effects (idle-active) ===", flush=True)
    print(table.head(30).round(3).to_string(index=False), flush=True)
    print("\n=== features with same sign across all three ===", flush=True)
    same = table[table["sign_agree"] == 1].sort_values(
        "mean_eff", key=lambda s: s.abs(), ascending=False
    )
    print(same.head(30).round(3).to_string(index=False), flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
