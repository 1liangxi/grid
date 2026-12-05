"""Volatility-targeted grid-width scan for SOL/ETH, no calm entry model.

Runs the grid on every 3d session in the blind sample, with the existing
early-stop rule, but changes the grid width from the current fixed
clip(rng72,2%,6%) to widths scaled from realized volatility or rng72.
"""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def width_from_rng72(row, mult):
    return float(np.clip(float(row["rng72"]) * mult, 0.02, 0.06))


def width_from_vol20(row, mult):
    return float(np.clip(float(row["vol20"]) * mult, 0.02, 0.06))


def simulate_width(
    df: pd.DataFrame,
    symbol: str,
    width_fn,
    min_hours: int,
    range_mult: float,
    er_thr: float,
) -> np.ndarray:
    df1m = load_1m(symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    rets = np.full(len(df), np.nan)
    for i in df.index[m]:
        r = df.loc[i]
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
        kt = kill_time(sub, float(r["rng72"]), min_hours, range_mult, er_thr)
        if kt is not None:
            sub = sub[sub["ts_utc"] <= kt]
        if len(sub) < 60:
            continue
        width = width_fn(r)
        res = run_neutral_lockdown(
            to_arrays(sub),
            CAP,
            NL,
            width,
            MAKER_FEE,
            TAKER_FEE,
            FUNDING,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode="both_pay",
            lock_levels=6,
            disaster_buffer=0.06,
        )
        rets[i] = res["net_pnl_pct"] / 100.0
    return rets


def metrics(df: pd.DataFrame, rets: np.ndarray) -> dict:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[m]
    r = r[np.isfinite(r)]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    win = float((r > 0).mean() * 100) if len(r) else np.nan
    years = {}
    for y in TEST_YEARS:
        idx = (df["year"] == y).to_numpy() & m & np.isfinite(rets)
        rr = rets[idx]
        years[y] = round(float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0, 2)
    return {"cum": cum, "win": win, "n": len(r), "years": years}


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    configs = {
        "current": lambda r: width_from_rng72(r, 1.0),
        "rng75": lambda r: width_from_rng72(r, 0.75),
        "vol08": lambda r: width_from_vol20(r, 0.8),
        "vol10": lambda r: width_from_vol20(r, 1.0),
        "vol12": lambda r: width_from_vol20(r, 1.2),
    }
    for sym, min_hours, rm, er in (
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ):
        df = prepare(sym, btc)
        print(f"\n=== {sym}: all-session vol-target width scan ===", flush=True)
        for name, fn in configs.items():
            rets = simulate_width(df, sym, fn, min_hours, rm, er)
            m = metrics(df, rets)
            print(
                f"  {name:8s}: cum={m['cum']:+7.2f}% win={m['win']:.0f}% "
                f"n={m['n']} years={m['years']}",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
