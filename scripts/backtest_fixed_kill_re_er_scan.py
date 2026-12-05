"""Scan fixed kill range_mult / ER threshold around the current rule."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import (  # noqa: E402
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def early_returns_for_params(
    df: pd.DataFrame,
    dep: np.ndarray,
    symbol: str,
    min_hours: int,
    range_mult: float,
    er_thr: float,
) -> np.ndarray:
    df1m = load_1m(symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    rets = df["ret"].to_numpy().copy()
    for i in df.index[dep & m]:
        r = df.loc[i]
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
        kt = kill_time(sub, float(r["rng72"]), min_hours, range_mult, er_thr)
        if kt is None:
            continue
        sub_until = sub[sub["ts_utc"] <= kt]
        if len(sub_until) < 60:
            continue
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub_until),
            CAP,
            NL,
            rp,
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


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> tuple[float, float]:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    return cum, false_cum


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym, min_hours in (("SOLUSDT", 12), ("ETHUSDT", 8)):
        print(f"\n=== {sym} (min_hours={min_hours}) ===", flush=True)
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)
        results = []
        for range_mult in (1.25, 1.5, 1.75, 2.0):
            for er_thr in (0.75, 0.80, 0.85):
                rets = early_returns_for_params(df, dep, sym, min_hours, range_mult, er_thr)
                cum, false_cum = metrics(df, dep, rets)
                results.append((cum, false_cum, range_mult, er_thr))
                print(
                    f"  rm={range_mult:.2f} er={er_thr:.2f}: "
                    f"cum={cum:+8.2f}% false={false_cum:+8.2f}%",
                    flush=True,
                )
        results.sort(reverse=True)
        best = results[0]
        print(
            f"  best: rm={best[2]:.2f} er={best[3]:.2f} "
            f"cum={best[0]:+.2f}% false={best[1]:+.2f}%"
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
