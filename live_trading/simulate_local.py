"""Local historical-data simulation of the final FCFS strategy.

Uses the same local database/cached datasets as the research backtests and does
not connect to Binance, Deribit, or SODEX.
"""

from __future__ import annotations

import json
import argparse
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from backtest_single_pool_force_trend_exact import (  # noqa: E402
    grid_events,
    simulate,
    trend_events,
)
from backtest_three_coin_portfolio import btc_returns, eth_returns, sol_returns  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    args = parser.parse_args()
    t0 = time.time()
    grid = pd.DataFrame(
        grid_events(btc_returns(), 7)
        + grid_events(sol_returns(), 3)
        + grid_events(eth_returns(), 3)
    )
    trend_list, daily_by_coin = trend_events()
    trend = pd.DataFrame(trend_list)
    events = pd.concat([grid, trend], ignore_index=True)
    if args.start:
        start_ts = pd.Timestamp(args.start, tz="UTC")
        events = events[events["start"] >= start_ts]
    if args.end:
        end_ts = pd.Timestamp(args.end, tz="UTC")
        events = events[events["start"] < end_ts]
    events["kind_rank"] = events["kind"].map({"grid": 0, "trend": 1})
    events = events.sort_values(["start", "kind_rank"]).reset_index(drop=True)

    cum, dd, accepted, total = simulate(events, daily_by_coin)

    event_rows = []
    for _, row in events.iterrows():
        event_rows.append(
            {
                "start": row["start"].isoformat(),
                "end": row["end"].isoformat(),
                "kind": row["kind"],
                "coin": row.get("coin", ""),
                "ret_pct": round(float(row["ret"]) * 100, 4),
                "side": row.get("side"),
            }
        )

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "local_historical_simulation",
        "initial_capital_usd": 400,
        "leverage": 3,
        "summary": {
            "grid_events": int((events["kind"] == "grid").sum()),
            "trend_events": int((events["kind"] == "trend").sum()),
            "accepted_events": accepted,
            "total_events": total,
            "cumulative_return_pct": round(cum, 2),
            "max_drawdown_pct": round(dd, 2),
        },
        "events": event_rows,
    }

    out_dir = os.path.join(ROOT, "output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "local_simulation_report.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)

    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"report={out_path}")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
