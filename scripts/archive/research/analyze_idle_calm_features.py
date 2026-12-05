"""Feature anatomy: idle windows, recognized ranges, and true calm."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402
from backtest_identifiability_auc import load_base  # noqa: E402
from estimate_active_time import btc_intervals, eth_intervals, sol_intervals  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)
FEATS = [
    "rng72",
    "er5",
    "er10",
    "adx",
    "pos10",
    "vol20",
    "ret5",
    "ret10",
    "fnd_last",
    "fnd7_abs",
    "fnd30_abs",
]


def in_intervals(ts, intervals):
    ms = int(ts.timestamp() * 1000)
    return any(s <= ms <= e for s, e in intervals)


def main() -> None:
    t0 = time.time()
    intervals = {
        "btc": btc_intervals(),
        "sol": sol_intervals(),
        "eth": eth_intervals(),
    }
    all_intervals = intervals["btc"] + intervals["sol"] + intervals["eth"]

    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = add_funding_features(load_base(sym), load_funding_series(sym))
        df["global_idle"] = ~df["start"].apply(lambda s: in_intervals(s, all_intervals))
        df["own_active"] = df["start"].apply(lambda s: in_intervals(s, intervals[sym.lower().split("usdt")[0]]))
        df = df[df["year"].isin(TEST_YEARS)]

        print(f"\n=== {sym}: feature means by group ===", flush=True)
        groups = {
            "global_idle": df["global_idle"],
            "global_active": ~df["global_idle"],
            "calm": df["calm"] == 1,
            "trend": df["calm"] == 0,
            "recognized_range": df["own_active"],
            "missed_calm": (df["calm"] == 1) & (~df["own_active"]),
            "false_range": (df["calm"] == 0) & (df["own_active"]),
        }
        rows = []
        for gname, mask in groups.items():
            sub = df[mask]
            if len(sub) == 0:
                continue
            row = {"group": gname, "n": len(sub)}
            for c in FEATS:
                row[c] = float(sub[c].mean())
            rows.append(row)
        summary = pd.DataFrame(rows).set_index("group")
        print(summary.round(4).to_string(), flush=True)

        print("\n  effect size vs global_active (idle - active)/pooled_std:", flush=True)
        for c in FEATS:
            idle = df.loc[df["global_idle"], c].dropna()
            active = df.loc[~df["global_idle"], c].dropna()
            if len(idle) < 5 or len(active) < 5:
                continue
            pooled = np.sqrt((idle.std() ** 2 + active.std() ** 2) / 2)
            eff = (idle.mean() - active.mean()) / pooled if pooled > 0 else np.nan
            print(f"    {c:12s}: idle_mean={idle.mean():+.4f} active_mean={active.mean():+.4f} eff={eff:+.2f}", flush=True)

    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
