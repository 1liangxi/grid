"""Per-event-type full-session screen for macro blackout."""

from __future__ import annotations

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_macro_blackout_screen import (  # noqa: E402
    event_distances,
    full_session_metrics,
    load_events,
)


def main() -> None:
    btc = load_cached("BTCUSDT")
    combos = {
        "CPI": ("CPI",),
        "FOMC": ("FOMC",),
        "NFP": ("NFP",),
        "ALL": ("CPI", "FOMC", "NFP"),
    }
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, df = sol_ml_deploy(df)
        else:
            raw, df = eth_cross_deploy(df)
            dep = raw & (df["pos10"] <= 0.90).to_numpy()
        print(f"\n=== {sym}: per-event-type full-session screen ===", flush=True)
        for name, types in combos.items():
            events = load_events(types)
            future_dist, recent_dist = event_distances(df["start"], events)
            fh = future_dist / 3_600_000.0
            rh = recent_dist / 3_600_000.0
            future24 = dep & (fh <= 24)
            around24 = dep & ((fh <= 24) | (rh <= 24))
            mf = full_session_metrics(df, future24)
            ma = full_session_metrics(df, around24)
            print(
                f"{name:4s} future24: cum={mf['cum']:+7.2f}% false={mf['false']:+7.2f}% "
                f"n={mf['n']} prec={mf['prec']:.1f}%",
                flush=True,
            )
            print(
                f"{name:4s} around24: cum={ma['cum']:+7.2f}% false={ma['false']:+7.2f}% "
                f"n={ma['n']} prec={ma['prec']:.1f}%",
                flush=True,
            )


if __name__ == "__main__":
    main()
