"""Experiment 2: early-stop / kill switch for SOL and ETH deployed sessions.

Keeps the current entry masks fixed.  For each deployed 3d session, watches
hourly bars from entry.  If cumulative range expands too far beyond the
causal rng72 estimate, or the realized ER becomes too directional, close the
session early and simulate the grid only until that hour.

This tests whether false-positive cost can be reduced without changing the
entry model.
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
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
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


def kill_time(sub: pd.DataFrame, rng72: float, min_hours: int, range_mult: float, er_thr: float) -> pd.Timestamp | None:
    h = sub.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    if len(h) <= min_hours:
        return None
    start_price = float(sub["open"].iloc[0])
    closes = h["close"]
    log_ret = np.log(closes / closes.shift(1)).dropna()
    rng_allow = max(float(rng72) if np.isfinite(rng72) else 0.04, 0.01)
    for i in range(min_hours, len(h)):
        rng = (float(h["high"].iloc[: i + 1].max()) - float(h["low"].iloc[: i + 1].min())) / start_price
        if i < len(log_ret):
            lr = log_ret.iloc[: i + 1]
            denom = float(lr.abs().sum())
            er = float(abs(lr.sum()) / denom) if denom > 0 else 0.0
        else:
            er = 0.0
        if rng > rng_allow * range_mult or er > er_thr:
            return h.index[i]
    return None


def eval_symbol(symbol: str) -> None:
    t0 = time.time()
    if symbol == "SOLUSDT":
        dep, df = sol_ml_deploy(load_cached(symbol))
    else:
        raw, df = eth_cross_deploy(load_cached(symbol))
        dep = overlay(df, raw)
    df1m = load_1m(symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    dep_idx = df.index[dep & m]

    def base_metrics(rets: np.ndarray, label: str) -> None:
        r = rets[dep & m]
        cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        win = float((r > 0).mean() * 100) if len(r) else np.nan
        false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
        fr = rets[false_mask]
        false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
        print(f"  {label:28s}: cum={cum:+7.2f}% win={win:4.0f}% false_ret={false_cum:+7.2f}%")

    base_metrics(df["ret"].to_numpy(), "baseline full session")

    configs = (
        (12, 1.5, 0.80, "12h rng1.5 ER0.80"),
        (12, 2.0, 0.80, "12h rng2.0 ER0.80"),
        (24, 1.5, 0.80, "24h rng1.5 ER0.80"),
        (24, 2.0, 0.80, "24h rng2.0 ER0.80"),
    )
    for min_hours, range_mult, er_thr, label in configs:
        rets = df["ret"].to_numpy().copy()
        kills = 0
        for i in dep_idx:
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
            kills += 1
        print(f"  ({label} kills={kills})", flush=True)
        base_metrics(rets, label)
    print(f"  {symbol} done in {time.time()-t0:.0f}s", flush=True)


def main() -> None:
    print("=== Experiment 2: early-stop / kill switch ===", flush=True)
    eval_symbol("SOLUSDT")
    eval_symbol("ETHUSDT")


if __name__ == "__main__":
    main()
