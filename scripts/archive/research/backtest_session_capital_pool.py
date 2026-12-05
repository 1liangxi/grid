"""Session-level capital pool: capital is locked for a whole session."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_three_coin_portfolio import (  # noqa: E402
    btc_returns,
    eth_returns,
    max_dd_from_returns,
    sol_returns,
)


def events(frame: pd.DataFrame, duration_days: int) -> pd.DataFrame:
    out = []
    for _, r in frame[frame["dep"]].dropna(subset=["ret"]).iterrows():
        start = r["start"].tz_convert("UTC")
        out.append(
            {
                "start": start,
                "end": start + timedelta(days=duration_days),
                "ret": float(r["ret"]),
            }
        )
    return pd.DataFrame(out).sort_values("start").reset_index(drop=True)


def simulate(events: pd.DataFrame, max_slots: int):
    active = []  # list of (end, ret, fraction)
    equity = 1.0
    curve = []
    allocated_times = []

    def close_ended(now):
        nonlocal equity
        still = []
        for end, ret, frac in active:
            if end <= now:
                equity *= 1 + frac * ret
            else:
                still.append((end, ret, frac))
        return still

    for _, ev in events.iterrows():
        active = close_ended(ev["start"])
        idle = 1.0 - sum(x[2] for x in active)
        frac = min(1.0 / max_slots, idle)
        if frac > 1e-9:
            active.append((ev["end"], ev["ret"], frac))
        active.sort(key=lambda x: x[0])
        curve.append(equity)
        allocated_times.append((ev["start"], 1.0 - idle))

    # close remaining at last event end
    final_end = events["end"].max()
    active = close_ended(final_end)
    curve.append(equity)

    # average allocated fraction over calendar time using event intervals
    df_alloc = pd.DataFrame(allocated_times, columns=["start", "frac"])
    df_alloc["end"] = events["end"]
    df_alloc = df_alloc[df_alloc["frac"] > 0]
    if df_alloc.empty:
        avg_alloc = 0.0
    else:
        total_time = (events["end"].max() - events["start"].min()).total_seconds()
        union_sec = 0
        # Use active interval overlap approximated by event fractions
        for _, row in df_alloc.iterrows():
            union_sec += row["frac"] * (row["end"] - row["start"]).total_seconds()
        avg_alloc = union_sec / total_time if total_time else 0.0

    eq = np.array(curve)
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100)
    return (equity - 1) * 100, dd, avg_alloc * 100


def main() -> None:
    t0 = time.time()
    btc = events(btc_returns(), 7)
    sol = events(sol_returns(), 3)
    eth = events(eth_returns(), 3)
    all_events = pd.concat([btc, sol, eth], ignore_index=True).sort_values("start").reset_index(drop=True)
    print(f"events: BTC={len(btc)} SOL={len(sol)} ETH={len(eth)} total={len(all_events)}", flush=True)
    print("\n=== session-level capital pool ===", flush=True)
    for k in (1, 2, 3):
        cum, dd, util = simulate(all_events, k)
        print(
            f"max_slots={k}: cum={cum:+7.2f}% dd={dd:4.2f}% avg_alloc={util:4.1f}%",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
