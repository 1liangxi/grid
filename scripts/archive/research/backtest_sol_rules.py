"""SOL 3-day RULE detectors (no ML): adaptive percentile bands + ER/funding.

The settled BTC strategy is a rule (rng72 band + prior-week ER), not ML.  SOL
was only tested with ML; here we try pre-registered causal rules with adaptive
percentiles (per-coin, rolling, shift-1), deployed on the 3-day sessions.

Rules (pre-registered, no threshold search):
  R1: rng72 <= p70 & er5 < 0.50
  R2: rng72 in [p30,p70] & er5 < 0.45
  R3: rng72 <= p60 & fnd7_abs < 0.0002
  R4: er5 < 0.35 & rng72 <= p75
  R5: rng72 <= p70 & er5 < 0.50 & fnd7_abs <= rolling median
  R6: rng72 <= p50 & er5 < 0.50 (strict range only)

Walk-forward: select best rule on prior 3y, blind-test 2023-2026.

Usage:
  python scripts/backtest_sol_rules.py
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

from backtest_calm_ml import overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    t0 = time.time()
    sol = load_cached("SOLUSDT")
    sol = sol.sort_values("start").reset_index(drop=True)
    # adaptive percentiles (causal: rolling on prior sessions, shift 1)
    w = 52
    sol["rng_p30"] = sol["rng72"].rolling(w, min_periods=20).quantile(0.30).shift(1)
    sol["rng_p50"] = sol["rng72"].rolling(w, min_periods=20).quantile(0.50).shift(1)
    sol["rng_p60"] = sol["rng72"].rolling(w, min_periods=20).quantile(0.60).shift(1)
    sol["rng_p70"] = sol["rng72"].rolling(w, min_periods=20).quantile(0.70).shift(1)
    sol["rng_p75"] = sol["rng72"].rolling(w, min_periods=20).quantile(0.75).shift(1)
    sol["fnd_med"] = sol["fnd7_abs"].rolling(w, min_periods=20).median().shift(1)

    rules = {
        "R1 rng<=p70 & er5<0.5": (sol["rng72"] <= sol["rng_p70"]) & (sol["er5"] < 0.50),
        "R2 rng[p30,p70] & er5<0.45": (sol["rng72"] >= sol["rng_p30"]) &
                                       (sol["rng72"] <= sol["rng_p70"]) & (sol["er5"] < 0.45),
        "R3 rng<=p60 & fnd<0.0002": (sol["rng72"] <= sol["rng_p60"]) & (sol["fnd7_abs"] < 0.0002),
        "R4 er5<0.35 & rng<=p75": (sol["er5"] < 0.35) & (sol["rng72"] <= sol["rng_p75"]),
        "R5 rng<=p70 & er5<0.5 & fnd<=med": (sol["rng72"] <= sol["rng_p70"]) &
                                             (sol["er5"] < 0.50) & (sol["fnd7_abs"] <= sol["fnd_med"]),
        "R6 rng<=p50 & er5<0.5": (sol["rng72"] <= sol["rng_p50"]) & (sol["er5"] < 0.50),
    }
    print("=== SOL rule detectors: full-sample & blind ===")
    for name, raw in rules.items():
        dep = overlay(sol, raw.to_numpy())
        full = period_cum(sol, dep, list(range(2020, 2027)))
        blind = 1.0
        by = {}
        for ty in TEST_YEARS:
            m = (sol["year"] == ty).to_numpy() & dep
            r = np.where(m, sol["ret"].to_numpy(), 0.0)[m]
            o = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            blind *= 1 + o / 100
            by[ty] = round(o, 2)
        print(f"  {name:28s}: full={full:+7.2f}% blind={(blind-1)*100:+7.2f}% "
              f"n={int(dep.sum()):3d} years={by}", flush=True)

    print("\n=== walk-forward (select best on prior 3y) ===")
    oos = 1.0
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best, best_c = None, -10**9
        for name, raw in rules.items():
            dep = overlay(sol, raw.to_numpy())
            tm = np.isin(sol["year"].to_numpy(), train)
            r = np.where(tm & dep, sol["ret"].to_numpy(), 0.0)[tm]
            c = float((1 + r).prod() - 1) * 100
            if c > best_c:
                best_c, best = c, name
        dep = overlay(sol, rules[best].to_numpy())
        m = (sol["year"] == ty).to_numpy() & dep
        r = np.where(m, sol["ret"].to_numpy(), 0.0)[m]
        o = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        oos *= 1 + o / 100
        print(f"  test {ty}: chose {best} (train {best_c:+.2f}%) -> blind {o:+.2f}%")
    print(f"\nwalk-forward compound: {(oos-1)*100:+.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
