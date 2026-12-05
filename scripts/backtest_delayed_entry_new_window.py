"""Delayed confirmation followed by a fresh 72h grid window."""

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
from backtest_early_stop_sol_eth import load_1m  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_intraday_partial_auc import partial_features_for_symbol  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def grid_return_from(df1m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, rng72: float) -> float:
    sub = df1m[(df1m["ts_cn"] >= start) & (df1m["ts_cn"] < end)]
    if len(sub) < 60:
        return np.nan
    rp = float(np.clip(rng72, 0.02, 0.06))
    res = run_neutral_lockdown(
        to_arrays(sub),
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
    return res["net_pnl_pct"] / 100.0


def precompute_new_window_rets(df: pd.DataFrame, symbol: str, delays: tuple[int, ...]) -> dict[int, np.ndarray]:
    df1m = load_1m(symbol)
    out = {}
    for d in delays:
        arr = np.full(len(df), np.nan)
        for i, r in df.iterrows():
            start = r["start"] + timedelta(hours=d)
            end = start + timedelta(days=3)
            v = grid_return_from(df1m, start, end, float(r["rng72"]))
            if np.isfinite(v):
                arr[i] = v
        out[d] = arr
        print(f"  precomputed fresh-window {d}h returns", flush=True)
    return out


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> tuple[float, float, int]:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    return cum, false_cum, int((dep & m).sum())


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    delays = (6, 12, 24)
    for sym, min_hours, rm, er in (
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ):
        print(f"\n=== {sym}: delayed confirmation + fresh 72h ===", flush=True)
        df = prepare(sym, btc)
        partial = partial_features_for_symbol(sym, delays)
        for d in delays:
            cols = [c for c in partial.columns if c.startswith(f"p{d}_")]
            for c in cols:
                df[c] = partial[c].to_numpy()
        if sym == "SOLUSDT":
            cur_dep, _ = sol_ml_deploy(df)
        else:
            cur_dep, _ = eth_cross_deploy(df)

        base_early = early_returns_for_params(df, cur_dep, sym, min_hours, rm, er)
        c, f, n = metrics(df, cur_dep, base_early)
        print(f"  current+fixed: cum={c:+.2f}% false={f:+.2f}% n={n}", flush=True)

        rets_map = precompute_new_window_rets(df, sym, delays)
        print("  delay  rng_mult  er_thr  cum  false  n")
        for d in delays:
            rng = df[f"p{d}_rng"].to_numpy()
            er_part = df[f"p{d}_er"].to_numpy()
            rng72 = df["rng72"].to_numpy()
            rets_d = rets_map[d]
            for rng_mult in (1.0, 1.25, 1.5):
                for er_thr in (0.4, 0.5, 0.6, 0.7):
                    expected = rng72 * np.sqrt(d / 72)
                    dep = (
                        (rng <= expected * rng_mult)
                        & (er_part <= er_thr)
                        & np.isfinite(rets_d)
                    )
                    rets = np.where(dep, np.nan_to_num(rets_d, nan=0.0), 0.0)
                    cum, false_cum, n = metrics(df, dep, rets)
                    print(
                        f"  {d:2d}h  {rng_mult:.2f}  {er_thr:.2f}  "
                        f"{cum:+7.2f}  {false_cum:+7.2f}  {n:3d}",
                        flush=True,
                    )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
