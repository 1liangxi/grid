"""Feature discrimination for ETH calm vs trend + rule-detector scan."""

from __future__ import annotations

import os
import pickle
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES, TEST_YEARS,
    add_funding_features, load_funding_series,
)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    df = load_cached("ETHUSDT")
    btc = load_cached("BTCUSDT")
    btc_map = {s: (r, e, fl, f7, f30) for s, r, e, fl, f7, f30 in zip(
        btc["start"], btc["rng72"], btc["er5"],
        btc["fnd_last"], btc["fnd7_mean"], btc["fnd30_mean"])}
    vals = [btc_map.get(s, (np.nan,) * 5) for s in df["start"]]
    df["btc_rng72"] = [v[0] for v in vals]
    df["btc_er5"] = [v[1] for v in vals]
    df["btc_fnd_last"] = [v[2] for v in vals]
    df["btc_fnd7"] = [v[3] for v in vals]
    df["btc_fnd30"] = [v[4] for v in vals]

    calm = df[df["calm"] == 1]
    trend = df[df["calm"] == 0]
    print("=== ETH feature discrimination (calm n=%d vs trend n=%d) ===" % (len(calm), len(trend)))
    all_feats = FEATURES + FUND_FEATURES + ["btc_rng72", "btc_er5", "btc_fnd7", "btc_fnd30"]
    rows = []
    for c in all_feats:
        mc, mt = calm[c].mean(), trend[c].mean()
        sc, st = calm[c].std(), trend[c].std()
        eff = (mc - mt) / max((sc + st) / 2, 1e-9)
        rows.append((c, mc, mt, eff))
    rows.sort(key=lambda x: -abs(x[3]))
    for c, mc, mt, eff in rows[:20]:
        print(f"  {c:12s} calm={mc:+.4f} trend={mt:+.4f} eff={eff:+.2f}")

    # rule detectors: percentile-based calm bands on best features
    print("\n=== ETH rule detectors (walk-forward select, blind 2023-2026) ===")
    base_feats = ["rng72", "er5", "rng10", "fnd7_abs", "fnd30_std", "adx", "pos10"]
    # simple percentile gate: deploy if feature below its rolling median (causal)
    # use prior-session values only via shift on precomputed rolling stats
    for col in base_feats:
        med = df[col].rolling(40, min_periods=10).median().shift(1)
        gate = df[col] <= med
        dep = overlay(df, gate.to_numpy())
        cum = period_cum(df, dep, TEST_YEARS)
        n = int(dep.sum())
        print(f"  {col} <= rolling-median: cum={cum:+.2f}% n={n}")
    # combination: rng72 low & er5 low & fnd7_abs low
    for combo_name, mask in {
        "rng&er": (df["rng72"] <= df["rng72"].rolling(40, min_periods=10).median().shift(1)) &
                  (df["er5"] <= df["er5"].rolling(40, min_periods=10).median().shift(1)),
        "rng&er&fnd": (df["rng72"] <= df["rng72"].rolling(40, min_periods=10).median().shift(1)) &
                      (df["er5"] <= df["er5"].rolling(40, min_periods=10).median().shift(1)) &
                      (df["fnd7_abs"] <= df["fnd7_abs"].rolling(40, min_periods=10).median().shift(1)),
        "rng&adx": (df["rng72"] <= df["rng72"].rolling(40, min_periods=10).median().shift(1)) &
                   (df["adx"] <= df["adx"].rolling(40, min_periods=10).median().shift(1)),
    }.items():
        dep = overlay(df, mask.to_numpy())
        cum = period_cum(df, dep, TEST_YEARS)
        n = int(dep.sum())
        prec = float(df.loc[mask & (df.index.isin(df.index[mask])), "calm"].mean() * 100)
        print(f"  {combo_name}: cum={cum:+.2f}% n={n} prec={prec:.0f}%")


if __name__ == "__main__":
    main()
