"""Cross-coin angle: does BTC-confirmed calm environment improve ETH/SOL grids?

BTC weekly B0 (rng72 band + prior ER) is reliable (+39%).  ETH/SOL calm is
correlated with BTC calm (56-58% P).  Test: within BTC-confirmed calm weeks,
do ETH/SOL 3-day sessions earn more?  If yes -> BTC signal + small-coin grid
is a viable combination.

Usage:
  python scripts/backtest_cross_regime.py
"""

from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT").sort_values("start").reset_index(drop=True)
    eth = load_cached("ETHUSDT").sort_values("start").reset_index(drop=True)
    sol = load_cached("SOLUSDT").sort_values("start").reset_index(drop=True)

    # BTC weekly B0 confirmation (causal: prior-week data)
    # approximate with BTC 3d sessions: calm-confirmed env = prev BTC session calm
    btc["prev_calm"] = btc["calm"].shift(1)
    btc["prev_rng_low"] = btc["sess_rng"].shift(1) <= btc["sess_rng"].rolling(52, min_periods=20).median().shift(2)

    for sym, df in (("ETH", eth), ("SOL", sol)):
        idx = set(btc["start"]).intersection(df["start"])
        b2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
        d2 = df[df["start"].isin(idx)].reset_index(drop=True)
        b2 = b2.set_index("start").reindex(d2["start"]).reset_index()
        blind = d2["year"].isin((2023, 2024, 2025, 2026))
        env_calm = b2["prev_calm"] == 1
        env_not = b2["prev_calm"] == 0
        print(f"\n=== {sym}: BTC prev-session calm as environment ===")
        for label, m in (("BTC calm env", env_calm & blind), ("BTC trend env", env_not & blind)):
            r = d2.loc[m, "ret"]
            calm_rate = float(d2.loc[m, "calm"].mean() * 100) if m.sum() else 0.0
            cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            print(f"  {label:16s}: n={int(m.sum()):4d} avg={r.mean()*100:+.3f}% "
                  f"calm_rate={calm_rate:.0f}% cum={cum:+7.2f}%")
        # deploy only in BTC-calm env: fixed-grid return
        dep = env_calm & blind
        r = d2.loc[dep, "ret"]
        cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        by = {}
        for ty in (2023, 2024, 2025, 2026):
            m = (d2["year"] == ty) & env_calm
            rr = d2.loc[m, "ret"]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2) if len(rr) else 0.0
        print(f"  BTC-calm-env deploy: cum={cum:+.2f}% years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
