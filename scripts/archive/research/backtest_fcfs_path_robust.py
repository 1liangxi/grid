"""Path robustness for FCFS K=1 session capital pool."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_fcfs_accurate import simulate  # noqa: E402
from backtest_three_coin_portfolio import btc_returns, eth_returns, sol_returns  # noqa: E402


def labeled_events(frame: pd.DataFrame, duration_days: int, coin: str) -> pd.DataFrame:
    out = []
    for _, r in frame[frame["dep"]].dropna(subset=["ret"]).iterrows():
        start = r["start"].tz_convert("UTC")
        out.append(
            {
                "start": start,
                "end": start + timedelta(days=duration_days),
                "ret": float(r["ret"]),
                "coin": coin,
            }
        )
    return pd.DataFrame(out)


def main() -> None:
    t0 = time.time()
    base = pd.concat(
        [
            labeled_events(btc_returns(), 7, "btc"),
            labeled_events(sol_returns(), 3, "sol"),
            labeled_events(eth_returns(), 3, "eth"),
        ],
        ignore_index=True,
    )

    # Explicit priority orders
    orders = {
        "btc_eth_sol": ["btc", "eth", "sol"],
        "btc_sol_eth": ["btc", "sol", "eth"],
        "sol_eth_btc": ["sol", "eth", "btc"],
        "eth_btc_sol": ["eth", "btc", "sol"],
    }
    print("=== FCFS K=1 path robustness ===", flush=True)
    for name, order in orders.items():
        priority = {c: i for i, c in enumerate(order)}
        ev = base.copy()
        ev["priority"] = ev["coin"].map(priority)
        ev = ev.sort_values(["start", "priority"]).reset_index(drop=True)
        cum, dd, util, accepted, total = simulate(ev, 1)
        print(
            f"{name:14s}: cum={cum:+7.2f}% dd={dd:4.2f}% "
            f"util={util:4.1f}% accepted={accepted}/{total}",
            flush=True,
        )

    # Random tie-break seeds
    rng = np.random.default_rng(7)
    cums, dds, utils = [], [], []
    for seed in range(20):
        ev = base.copy()
        # shuffle order of simultaneous starts
        ev = ev.sort_values("start").reset_index(drop=True)
        for start, grp in ev.groupby("start", sort=False):
            if len(grp) > 1:
                order = rng.permutation(grp.index.to_numpy())
                ev.loc[grp.index, "coin"] = ev.loc[order, "coin"].to_numpy()
        cum, dd, util, accepted, total = simulate(ev, 1)
        cums.append(cum)
        dds.append(dd)
        utils.append(util)
    print("\nrandom same-start ordering (20 seeds):", flush=True)
    print(f"  cum p5={np.percentile(cums,5):+.2f}% p50={np.percentile(cums,50):+.2f}% p95={np.percentile(cums,95):+.2f}%")
    print(f"  dd  p5={np.percentile(dds,5):.2f}% p50={np.percentile(dds,50):.2f}% p95={np.percentile(dds,95):.2f}%")
    print(f"  util p5={np.percentile(utils,5):.1f}% p50={np.percentile(utils,50):.1f}% p95={np.percentile(utils,95):.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
