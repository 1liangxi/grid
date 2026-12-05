"""Accurate FCFS and fixed-slot session capital pool."""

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
        out.append({"start": start, "end": start + timedelta(days=duration_days), "ret": float(r["ret"])})
    return pd.DataFrame(out)


def simulate(events: pd.DataFrame, max_slots: int):
    active = []  # end, ret, frac
    equity = 1.0
    timeline = []

    def close_ended(now):
        nonlocal equity
        still = []
        for end, ret, frac in active:
            if end <= now:
                equity *= 1 + frac * ret
                timeline.append((end, equity))
            else:
                still.append((end, ret, frac))
        return still

    accepted = 0
    for _, ev in events.iterrows():
        active = close_ended(ev["start"])
        idle = 1.0 - sum(x[2] for x in active)
        frac = min(1.0 / max_slots, idle)
        if frac > 1e-9:
            active.append((ev["end"], ev["ret"], frac))
            accepted += 1
        timeline.append((ev["start"], equity))
        active.sort(key=lambda x: x[0])

    active = close_ended(events["end"].max())
    timeline.append((events["end"].max(), equity))

    # Daily average allocation: allocate each accepted event fraction over its duration.
    day_index = pd.date_range(events["start"].min().normalize(), events["end"].max().normalize(), freq="D", tz="UTC")
    alloc = pd.Series(0.0, index=day_index)
    # Re-run event acceptance to collect active intervals; simpler: collect during simulation above.
    # We'll recompute accepted intervals here with same logic.
    active_intervals = []
    active2 = []
    for _, ev in events.iterrows():
        active2 = [(end, ret, frac) for end, ret, frac in active2 if end > ev["start"]]
        for end, ret, frac in active2:
            if end <= ev["start"]:
                continue
        idle = 1.0 - sum(x[2] for x in active2)
        frac = min(1.0 / max_slots, idle)
        if frac > 1e-9:
            active2.append((ev["end"], ev["ret"], frac))
            active_intervals.append((ev["start"], ev["end"], frac))

    for s, e, frac in active_intervals:
        days = pd.date_range(s.normalize(), e.normalize(), freq="D", tz="UTC")
        alloc.loc[days.intersection(alloc.index)] += frac
    avg_alloc = float(alloc.clip(upper=1.0).mean() * 100)

    eq = np.array([x[1] for x in sorted(timeline)])
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100)
    return (equity - 1) * 100, dd, avg_alloc, accepted, len(events)


def main() -> None:
    t0 = time.time()
    all_events = pd.concat(
        [events(btc_returns(), 7), events(sol_returns(), 3), events(eth_returns(), 3)],
        ignore_index=True,
    ).sort_values("start").reset_index(drop=True)
    print(f"total events={len(all_events)}", flush=True)
    print("\n=== accurate session capital pool ===", flush=True)
    for k in (1, 2, 3):
        cum, dd, util, accepted, total = simulate(all_events, k)
        print(
            f"K={k}: cum={cum:+7.2f}% dd={dd:4.2f}% avg_alloc={util:4.1f}% "
            f"accepted={accepted}/{total}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
