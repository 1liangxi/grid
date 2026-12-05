"""Combined SOL/ETH candidates after the six experiments.

SOL: current ML entry + external veto + 12h early-stop.
ETH: state-follow entry + re-anchor 2% + 12h early-stop.

This is a candidate-level validation, not a new parameter sweep.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import overlay  # noqa: E402
from backtest_early_stop_sol_eth import kill_time  # noqa: E402
from backtest_eth_statefollow_protocol import load_cached as load_eth_base  # noqa: E402
from backtest_eth_statefollow_protocol import state_follow_mask  # noqa: E402
from backtest_final_compare import load_cached, sol_ml_deploy  # noqa: E402
from backtest_oi_ratio_recent import build_flow_frame  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)


def load_1m(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn,
        params=(symbol,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert("Asia/Shanghai")
    return df.sort_values("ts_utc").reset_index(drop=True)


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray | None, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    truem = m & (df["calm"] == 1).to_numpy()
    hit = depm & truem
    n_dep = int(depm.sum())
    n_true = int(truem.sum())
    n_hit = int(hit.sum())
    prec = n_hit / n_dep * 100 if n_dep else 0.0
    cov = n_hit / n_true * 100 if n_true else 0.0
    if rets is None:
        r = df.loc[depm, "ret"].to_numpy()
    else:
        r = rets[depm]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false = df.loc[depm & (df["calm"] == 0).to_numpy(), "ret"].to_numpy()
    false_cum = float((1 + false).prod() - 1) * 100 if len(false) else 0.0
    print(
        f"  {label:22s}: cum={cum:+7.2f}% n={n_dep:3d} "
        f"prec={prec:4.0f}% cov={cov:4.0f}% false_ret={false_cum:+7.2f}%"
    )


def sol_test() -> None:
    df0 = load_cached("SOLUSDT")
    dep_ml, df = sol_ml_deploy(df0)
    flow = build_flow_frame("SOLUSDT", df["start"])
    df = df.merge(flow, on="start", how="left")
    veto = (
        (np.abs(df["oi_z_7d"]) > 2.0)
        | (np.abs(df["ls_z_7d"]) > 2.0)
        | (df["buy_rank_7d"] > 0.90)
        | (df["buy_rank_7d"] < 0.10)
        | (df["fnd7_abs"] > 0.0002)
    ).fillna(False).to_numpy()
    dep_veto = dep_ml & ~veto
    print("\n=== SOL combined ===")
    metrics(df, dep_ml, None, "ML baseline")
    metrics(df, dep_veto, None, "ML + veto")

    df1m = load_1m("SOLUSDT")
    rets = df["ret"].to_numpy().copy()
    dep_idx = df.index[dep_veto]
    kills = 0
    for i in dep_idx:
        r = df.loc[i]
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) < 500:
            continue
        kt = kill_time(sub, float(r["rng72"]), 12, 1.5, 0.80)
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
            lock_levels=LOCK,
            disaster_buffer=0.06,
        )
        rets[i] = res["net_pnl_pct"] / 100.0
        kills += 1
    metrics(df, dep_veto, rets, f"ML+veto+earlystop(k={kills})")


def eth_test() -> None:
    base = load_eth_base("ETHUSDT").sort_values("start").reset_index(drop=True)
    dep = state_follow_mask(base)
    print("\n=== ETH combined ===")
    df1m = load_1m("ETHUSDT")

    # reanchor without early stop
    rets_full = base["ret"].to_numpy().copy()
    for i in base.index[dep]:
        r = base.loc[i]
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) < 500:
            continue
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_reanchor_grid(
            to_arrays(sub),
            CAP,
            NL,
            rp,
            MAKER_FEE,
            TAKER_FEE,
            FUNDING,
            skip_band=0.25,
            funding_mode="both_pay",
            reanchor_pct=0.02,
            lock_levels=LOCK,
        )
        rets_full[i] = res["net_pnl_pct"] / 100.0
    metrics(base, dep, rets_full, "state+reanchor")

    rets_stop = base["ret"].to_numpy().copy()
    kills = 0
    for i in base.index[dep]:
        r = base.loc[i]
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) < 500:
            continue
        kt = kill_time(sub, float(r["rng72"]), 12, 1.5, 0.80)
        sub_use = sub[sub["ts_utc"] <= kt] if kt is not None else sub
        if len(sub_use) < 60:
            continue
        if kt is not None:
            kills += 1
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_reanchor_grid(
            to_arrays(sub_use),
            CAP,
            NL,
            rp,
            MAKER_FEE,
            TAKER_FEE,
            FUNDING,
            skip_band=0.25,
            funding_mode="both_pay",
            reanchor_pct=0.02,
            lock_levels=LOCK,
        )
        rets_stop[i] = res["net_pnl_pct"] / 100.0
    metrics(base, dep, rets_stop, f"state+reanchor+stop(k={kills})")


def main() -> None:
    t0 = time.time()
    sol_test()
    eth_test()
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
