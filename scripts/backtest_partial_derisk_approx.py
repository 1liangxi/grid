"""First-order partial de-risk approximation after fixed kill trigger."""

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


def pre_trigger_return(df1m: pd.DataFrame, r: pd.Series, kt: pd.Timestamp) -> float:
    sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < kt)]
    if len(sub) < 60:
        return np.nan
    rp = float(np.clip(r["rng72"], 0.02, 0.06))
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


def trigger(df1m: pd.DataFrame, r: pd.Series, min_hours: int, rm: float, er: float) -> pd.Timestamp | None:
    sub = df1m[
        (df1m["ts_cn"] >= r["start"])
        & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
    ]
    if len(sub) < 500:
        return None
    return kill_time(sub, float(r["rng72"]), min_hours, rm, er)


def build_rets(
    df: pd.DataFrame,
    dep: np.ndarray,
    symbol: str,
    min_hours: int,
    rm: float,
    er: float,
    scales: tuple[float, ...],
) -> dict[float, np.ndarray]:
    df1m = load_1m(symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    out = {scale: df["ret"].to_numpy().copy() for scale in scales}
    for i in df.index[dep & m]:
        r = df.loc[i]
        kt = trigger(df1m, r, min_hours, rm, er)
        if kt is None:
            continue
        kt_cn = kt.tz_convert("Asia/Shanghai")
        pre = pre_trigger_return(df1m, r, kt_cn)
        if not np.isfinite(pre):
            continue
        full = float(r["ret"])
        post = full - pre
        for scale in scales:
            out[scale][i] = pre + scale * post
    return out


def summarize(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    print(f"  {label:18s}: cum={cum:+8.2f}% false={false_cum:+8.2f}%")


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    configs = [
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ]
    scales = (0.0, 0.25, 0.5, 0.75, 1.0)
    for sym, min_hours, rm, er in configs:
        print(f"\n=== {sym}: partial de-risk approximation ===", flush=True)
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)
        rets = build_rets(df, dep, sym, min_hours, rm, er, scales)
        for scale in scales:
            summarize(df, dep, rets[scale], f"keep_{scale:.2f}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
