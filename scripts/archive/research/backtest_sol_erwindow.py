"""Deep-dive SOL priorER windows: what makes 0.5-0.7 profitable?"""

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
    sym = "SOLUSDT"
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    df["prior_er"] = df["sess_er"].shift(1)
    df["prior_rng"] = df["sess_rng"].shift(1)
    blind = df["year"].isin((2023, 2024, 2025, 2026))

    print("=== SOL priorER windows: session characteristics (blind) ===")
    for lo, hi in ((0.0, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 1.01)):
        m = blind & df["prior_er"].between(lo, hi)
        if m.sum() < 10:
            continue
        sub = df.loc[m]
        print(f"\npriorER[{lo:.1f},{hi:.1f}): n={len(sub)}")
        print(f"  ret: avg={sub['ret'].mean()*100:+.3f}% median={sub['ret'].median()*100:+.3f}% "
              f"win={(sub['ret']>0).mean()*100:.0f}%")
        print(f"  this-session: rng={sub['sess_rng'].mean():.3f} er={sub['sess_er'].mean():.3f} "
              f"calm_rate={(sub['calm']==1).mean()*100:.0f}%")
        print(f"  prior: rng={sub['prior_rng'].mean():.3f} er={sub['prior_er'].mean():.3f}")
        # stopped rate (disaster stops)
        print(f"  stopped_rate={sub['stopped'].mean()*100:.0f}%")

    print("\n=== 0.5-0.7 window per-year ===")
    m = blind & df["prior_er"].between(0.5, 0.7)
    for ty in (2023, 2024, 2025, 2026):
        mm = (df["year"] == ty) & df["prior_er"].between(0.5, 0.7)
        r = df.loc[mm, "ret"]
        if len(r):
            print(f"  {ty}: n={len(r)} avg={r.mean()*100:+.3f}% "
                  f"cum={float((1+r).prod()-1)*100:+.2f}%")

    print("\n=== strategy: deploy only priorER in [0.4,0.8] ===")
    for lo, hi in ((0.4, 0.8), (0.45, 0.75), (0.5, 0.7)):
        m = blind & df["prior_er"].between(lo, hi)
        r = df.loc[m, "ret"]
        cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        by = {}
        for ty in (2023, 2024, 2025, 2026):
            mm = (df["year"] == ty) & df["prior_er"].between(lo, hi)
            rr = df.loc[mm, "ret"]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2) if len(rr) else 0.0
        print(f"  priorER[{lo},{hi}]: cum={cum:+7.2f}% n={int(m.sum()):4d} years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
