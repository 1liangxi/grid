"""BTC/ETH/SOL calm-range overlap analysis (3d sessions)."""

from __future__ import annotations

import os
import pickle
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    btc = load_cached("BTCUSDT").sort_values("start").reset_index(drop=True)
    eth = load_cached("ETHUSDT").sort_values("start").reset_index(drop=True)
    sol = load_cached("SOLUSDT").sort_values("start").reset_index(drop=True)
    idx = set(btc["start"]).intersection(eth["start"]).intersection(sol["start"])
    btc = btc[btc["start"].isin(idx)].set_index("start").sort_index()
    eth = eth[eth["start"].isin(idx)].set_index("start").sort_index()
    sol = sol[sol["start"].isin(idx)].set_index("start").sort_index()
    n = len(btc)
    print(f"aligned sessions: {n}")
    print(f"calm rates: BTC {btc['calm'].mean()*100:.0f}%  "
          f"ETH {eth['calm'].mean()*100:.0f}%  SOL {sol['calm'].mean()*100:.0f}%")

    b = btc["calm"].to_numpy() == 1
    e = eth["calm"].to_numpy() == 1
    s = sol["calm"].to_numpy() == 1
    years = btc["year"].to_numpy()

    print("\n=== overlap matrix (share of all sessions) ===")
    combos = {
        "BTC & ETH": b & e,
        "BTC & SOL": b & s,
        "ETH & SOL": e & s,
        "ALL 3 calm": b & e & s,
        ">=2 calm": (b.astype(int) + e.astype(int) + s.astype(int)) >= 2,
        ">=1 calm": (b.astype(int) + e.astype(int) + s.astype(int)) >= 1,
        "all trend": (~b) & (~e) & (~s),
    }
    for name, m in combos.items():
        print(f"  {name:12s}: {m.mean()*100:5.1f}%  ({int(m.sum())} sessions)")

    print("\n=== conditional: P(other calm | one calm) ===")
    for base_name, base, others in (
        ("BTC", b, {"ETH": e, "SOL": s}),
        ("ETH", e, {"BTC": b, "SOL": s}),
        ("SOL", s, {"BTC": b, "ETH": e}),
    ):
        for oname, o in others.items():
            cond = float(o[base].mean() * 100) if base.any() else 0.0
            print(f"  P({oname} calm | {base_name} calm) = {cond:.0f}%  "
                  f"(base {o.mean()*100:.0f}%)")

    print("\n=== per-year overlap (>=2 calm share) ===")
    for y in (2023, 2024, 2025, 2026):
        m = years == y
        two = ((b[m].astype(int) + e[m].astype(int) + s[m].astype(int)) >= 2).mean()
        one = ((b[m].astype(int) + e[m].astype(int) + s[m].astype(int)) >= 1).mean()
        print(f"  {y}: >=2 calm {two*100:5.1f}%  >=1 calm {one*100:5.1f}%")


if __name__ == "__main__":
    main()
