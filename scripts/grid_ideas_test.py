"""Validate three GitHub-grid ideas on BTC 1m weekly sessions (2025-01~2026-08).

Ideas (see docs/README_GRID_IDEAS.md):
  1. per-level risk  (Hummingbot Triple Barrier)
  2. activation      (Hummingbot activation_bounds)
  3. lockdown        (AS-Grid)

Each config is evaluated 24/7 and under the ER<0.30 gate (the current best
baseline). Metrics: cumulative return, avg/week, win rate, max drawdown,
stop rate, round trips, fees.

Usage:
  python scripts/grid_ideas_test.py            # full run (all weeks)
  python scripts/grid_ideas_test.py --weeks 6  # smoke test
  python scripts/grid_ideas_test.py --symbol ETHUSDT
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import build_features, build_weeks, load_1m  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import (  # noqa: E402
    run_neutral_activation,
    run_neutral_baseline_arr,
    run_neutral_lockdown,
    run_neutral_per_level_risk,
    to_arrays,
)

CAP = 10_000.0
NL = 21
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
ER_GATE = 0.30
WEEKS: list[dict] = []  # populated in each worker


def build_week_rows(df1m, weeks) -> list[dict]:
    rows = []
    for ws in weeks["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        rows.append(
            {
                "week_start": ws,
                "year": ws.year,
                "er24": float(weeks.loc[weeks["week_start"] == ws, "er24"].iloc[0]),
                "rp": float(weeks.loc[weeks["week_start"] == ws, "rp"].iloc[0]),
                "bh": float(weeks.loc[weeks["week_start"] == ws, "bh"].iloc[0]),
                "arr": to_arrays(sub),
            }
        )
    return rows


def run_config(cfg: tuple[str, str, dict]) -> tuple[str, list[dict]]:
    """cfg = (name, engine_name, kwargs). Runs all weeks, returns per-week dicts."""
    name, engine_name, kw = cfg
    engines = {
        "baseline": run_neutral_baseline_arr,
        "per_level": run_neutral_per_level_risk,
        "activation": run_neutral_activation,
        "lockdown": run_neutral_lockdown,
    }
    fn = engines[engine_name]
    out = []
    for wk in WEEKS:
        res = fn(
            wk["arr"], CAP, NL, wk["rp"], MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.02, skip_band=0.25, funding_mode="both_pay", **kw,
        )
        out.append(
            {
                "week_start": wk["week_start"],
                "year": wk["year"],
                "er24": wk["er24"],
                "bh": wk["bh"],
                "ret": res["net_pnl_pct"] / 100.0,
                "trips": res["round_trips"],
                "stopped": res["stopped"],
                "fees": res["fees"],
                "maxdd": res["max_dd_pct"] / 100.0,
            }
        )
    return name, out


def stats(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    rets = pd.Series([r["ret"] for r in rows])
    eq = (1 + rets).cumprod()
    dd = float(((eq - eq.cummax()) / eq.cummax()).min()) if len(eq) else 0.0
    return {
        "n": len(rows),
        "cum": float((1 + rets).prod() - 1),
        "avg": float(rets.mean()),
        "win": float((rets > 0).mean()),
        "maxdd": dd,
        "stops": sum(1 for r in rows if r["stopped"]),
        "trips": sum(r["trips"] for r in rows),
        "fees": sum(r["fees"] for r in rows),
    }


def print_rows(rows: list[tuple[str, dict]]) -> None:
    print(f"{'config':<34}{'n':>4}{'cum%':>9}{'avg%':>8}{'win%':>7}{'maxDD%':>8}{'stops':>6}{'trips':>7}")
    for label, s in rows:
        if s.get("n", 0) == 0:
            print(f"{label:<34}{'--':>4}")
            continue
        print(
            f"{label:<34}{s['n']:>4}{s['cum']*100:>9.2f}{s['avg']*100:>8.3f}"
            f"{s['win']*100:>7.1f}{s['maxdd']*100:>8.2f}{s['stops']:>6}{s['trips']:>7}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks", type=int, default=None)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--sweep", action="store_true",
                        help="run lockdown disaster-buffer sweep only")
    args = parser.parse_args()

    t0 = time.time()
    df1m = load_1m(args.symbol)
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)
    weeks = build_weeks(df1m, h, f, max_weeks=args.weeks)
    print(f"weeks={len(weeks)}")

    global WEEKS
    WEEKS = build_week_rows(df1m, weeks)

    configs: list[tuple[str, str, dict]] = [
        ("baseline (current)", "baseline", {}),
        # 1) per-level Triple Barrier
        ("per-level SL 0.3%", "per_level", {"level_stop_pct": 0.003}),
        ("per-level SL 0.5%", "per_level", {"level_stop_pct": 0.005}),
        ("per-level SL 0.7%", "per_level", {"level_stop_pct": 0.007}),
        ("per-level SL 0.5% + time 24h", "per_level", {"level_stop_pct": 0.005, "max_hold_hours": 24}),
        ("per-level SL 0.5% + time 48h", "per_level", {"level_stop_pct": 0.005, "max_hold_hours": 48}),
        ("per-level SL 0.5% no-rearm", "per_level", {"level_stop_pct": 0.005, "rearm": False}),
        # 2) activation bounds
        ("activation 0.3%", "activation", {"act_pct": 0.003}),
        ("activation 0.5%", "activation", {"act_pct": 0.005}),
        ("activation 1.0%", "activation", {"act_pct": 0.010}),
        # 3) lockdown
        ("lockdown 4 levels", "lockdown", {"lock_levels": 4}),
        ("lockdown 6 levels", "lockdown", {"lock_levels": 6}),
        ("lockdown 8 levels", "lockdown", {"lock_levels": 8}),
        ("lockdown 6 + disaster 2%", "lockdown", {"lock_levels": 6, "disaster_buffer": 0.02}),
    ]
    if args.sweep:
        configs = [
            ("lockdown 6 [no stop]", "lockdown", {"lock_levels": 6}),
            ("lockdown 6 + disaster 3%", "lockdown", {"lock_levels": 6, "disaster_buffer": 0.03}),
            ("lockdown 6 + disaster 4%", "lockdown", {"lock_levels": 6, "disaster_buffer": 0.04}),
            ("lockdown 6 + disaster 5%", "lockdown", {"lock_levels": 6, "disaster_buffer": 0.05}),
            ("lockdown 6 + disaster 6%", "lockdown", {"lock_levels": 6, "disaster_buffer": 0.06}),
            ("lockdown 6 + disaster 8%", "lockdown", {"lock_levels": 6, "disaster_buffer": 0.08}),
            ("lockdown 10 levels [no stop]", "lockdown", {"lock_levels": 10}),
            ("lockdown 12 levels [no stop]", "lockdown", {"lock_levels": 12}),
        ]

    results: list[tuple[str, list[dict]]] = []
    if args.jobs > 1 and len(configs) > 1:
        import multiprocessing as mp

        ctx = mp.get_context("spawn")
        with ctx.Pool(args.jobs, initializer=_init_worker, initargs=(WEEKS,)) as pool:
            for i, res in enumerate(pool.imap_unordered(run_config, configs)):
                results.append(res)
                print(f"[{i+1}/{len(configs)}] {res[0]} done", flush=True)
    else:
        for cfg in configs:
            results.append(run_config(cfg))
    results.sort(key=lambda x: x[0])

    all_rows: list[dict] = []
    for year in (2025, 2026, None):
        print(f"\n=== {year or '2025+2026'} ===")
        for gate, gate_label in ((False, "24/7"), (True, f"ER<{ER_GATE}")):
            rows = []
            for name, wk_rows in results:
                sel = [r for r in wk_rows if (year is None or r["year"] == year)]
                if gate:
                    sel = [r for r in sel if r["er24"] < ER_GATE]
                rows.append((f"{name} [{gate_label}]", stats(sel)))
            print_rows(rows)
            for name, wk_rows in results:
                sel = [r for r in wk_rows if (year is None or r["year"] == year)]
                if gate:
                    sel = [r for r in sel if r["er24"] < ER_GATE]
                for r in sel:
                    all_rows.append(
                        {
                            "year": r["year"],
                            "week_start": r["week_start"],
                            "config": name,
                            "gate": gate_label,
                            "ret": r["ret"],
                            "bh": r["bh"],
                            "er24": r["er24"],
                            "trips": r["trips"],
                            "stopped": r["stopped"],
                        }
                    )

    out = os.path.join(ROOT, "output", f"grid_ideas_results_{args.symbol}.csv")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    pd.DataFrame(all_rows).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


def _init_worker(weeks: list[dict]) -> None:
    global WEEKS
    WEEKS = weeks


if __name__ == "__main__":
    main()
