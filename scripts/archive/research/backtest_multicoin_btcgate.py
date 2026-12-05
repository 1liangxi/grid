"""Multi-coin strategy: BTC market-calm signal gates deployment on BTC/ETH/SOL.

Motivation: calm sessions are consistently profitable on all three coins every
year, but per-coin absolute features drift across regimes (ETH calm rng72 is
0.065 in 2023 but 0.104 in 2025).  BTC's calm is more stable and BTC is the
market leader -> test whether a BTC-level signal (price + funding) generalises
to ETH/SOL better than their own features.

Usage:
  python scripts/backtest_multicoin_btcgate.py
"""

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
    btc = load_cached("BTCUSDT")
    eth = load_cached("ETHUSDT")
    sol = load_cached("SOLUSDT")

    # align on week/session start
    idx = set(btc["start"]).intersection(eth["start"]).intersection(sol["start"])
    btc = btc[btc["start"].isin(idx)].set_index("start").sort_index()
    eth = eth[eth["start"].isin(idx)].set_index("start").sort_index()
    sol = sol[sol["start"].isin(idx)].set_index("start").sort_index()
    print(f"aligned sessions: {len(btc)}")

    # correlation of calm labels
    print("\n=== calm label co-occurrence (BTC calm -> ETH/SOL calm) ===")
    for name, coin in (("ETH", eth), ("SOL", sol)):
        both = ((btc["calm"] == 1) & (coin["calm"] == 1)).mean()
        btc_calm = (btc["calm"] == 1).mean()
        cond = (coin["calm"] == 1)[btc["calm"] == 1].mean()
        print(f"  P(coin calm)={ (coin['calm']==1).mean()*100:.0f}%  "
              f"P(coin calm | BTC calm)={cond*100:.0f}%  (baseline {btc_calm*100:.0f}%)")

    # BTC-gate rules: deploy coin when BTC feature condition holds
    print("\n=== BTC-gated deployment on each coin (blind 2023-2026) ===")
    med = btc[["rng72", "er5", "fnd7_abs", "fnd7_std"]].rolling(40, min_periods=10).median().shift(1)
    gates = {
        "btc rng<=med": btc["rng72"] <= med["rng72"],
        "btc rng&er<=med": (btc["rng72"] <= med["rng72"]) & (btc["er5"] <= med["er5"]),
        "btc rng&er&fnd<=med": (btc["rng72"] <= med["rng72"]) & (btc["er5"] <= med["er5"]) &
                               (btc["fnd7_abs"] <= med["fnd7_abs"]),
        "btc rng&fnd7_std<=med": (btc["rng72"] <= med["rng72"]) & (btc["fnd7_std"] <= med["fnd7_std"]),
        "btc calm label": btc["calm"] == 1,
    }
    for gname, gate in gates.items():
        line = f"  {gname:26s}"
        for cname, coin in (("BTC", btc), ("ETH", eth), ("SOL", sol)):
            dep = overlay(coin, gate.to_numpy())
            cum = period_cum(coin, dep, TEST_YEARS)
            line += f" | {cname} {cum:+.1f}%"
        print(line)

    # combined portfolio: same capital split across coins, all deploy on BTC gate
    print("\n=== combined (sum of deployed session returns, 1/3 capital each) ===")
    for gname, gate in gates.items():
        deps = []
        for coin in (btc, eth, sol):
            dep = overlay(coin, gate.to_numpy())
            deps.append(dep)
        # portfolio return per session = mean of the three coin returns (equal split)
        pr = pd.Series(0.0, index=btc.index)
        for dep, coin in zip(deps, (btc, eth, sol)):
            r = np.where(dep, coin["ret"].to_numpy(), 0.0)
            pr += pd.Series(r, index=coin.index) / 3.0
        m = np.isin(pr.index.year, TEST_YEARS)
        rr = pr.to_numpy()[m]
        cum = float((1 + rr).prod() - 1) * 100
        n = int((np.vstack(deps).sum(axis=0) > 0)[m].sum())
        print(f"  {gname:26s}: combined {cum:+.2f}%  sessions_any={n}")

    # sanity: per-coin own-signal baselines
    print("\n=== per-coin own rolling-median gate (reference) ===")
    for cname, coin in (("BTC", btc), ("ETH", eth), ("SOL", sol)):
        med_own = coin[["rng72", "er5"]].rolling(40, min_periods=10).median().shift(1)
        gate = (coin["rng72"] <= med_own["rng72"]) & (coin["er5"] <= med_own["er5"])
        dep = overlay(coin, gate.to_numpy())
        cum = period_cum(coin, dep, TEST_YEARS)
        print(f"  {cname}: own rng&er gate {cum:+.2f}%")


if __name__ == "__main__":
    main()
