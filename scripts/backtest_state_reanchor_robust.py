"""Robustness validation for state-follow + re-anchor on SOL and ETH.

Fixed protocols:
  SOL: er_enter=0.50, er_exit=0.65, reanchor=2.0%
  ETH: er_enter=0.30, er_exit=0.65, reanchor=2.0%
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_early_stop_sol_eth import kill_time  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import to_arrays  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)


def load_base(symbol: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{symbol}.pkl"), "rb") as f:
        return pickle.load(f)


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


def state_follow_mask(df: pd.DataFrame, er_enter: float, er_exit: float) -> np.ndarray:
    roll_lo = df["sess_rng"].rolling(52, min_periods=20).quantile(0.25).shift(1)
    roll_hi = df["sess_rng"].rolling(52, min_periods=20).quantile(0.60).shift(1)
    n = len(df)
    dep = np.zeros(n, dtype=bool)
    active = False
    for i in range(1, n):
        p = df.iloc[i - 1]
        rng, er = p["sess_rng"], p["sess_er"]
        lo, hi = roll_lo.iloc[i - 1], roll_hi.iloc[i - 1]
        if np.isnan(lo) or np.isnan(hi):
            active = False
        elif active:
            if rng > hi * 1.25 or er > er_exit:
                active = False
        else:
            if lo <= rng <= hi and er < er_enter:
                active = True
        dep[i] = active
    return dep


def sim_reanchor(
    df: pd.DataFrame,
    df1m: pd.DataFrame,
    dep: np.ndarray,
    re_pct: float,
    use_early_stop: bool = False,
) -> tuple[np.ndarray, int]:
    rets = df["ret"].to_numpy().copy()
    kills = 0
    for i in df.index[dep]:
        r = df.loc[i]
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) < 500:
            continue
        kt = None
        if use_early_stop:
            kt = kill_time(sub, float(r["rng72"]), 12, 1.5, 0.80)
            if kt is not None:
                kills += 1
        sub_use = sub[sub["ts_utc"] <= kt] if kt is not None else sub
        if len(sub_use) < 60:
            continue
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
            reanchor_pct=re_pct,
            lock_levels=LOCK,
        )
        rets[i] = res["net_pnl_pct"] / 100.0
    return rets, kills


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray, label: str, kills: int = 0) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    r = rets[depm]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = depm & (df["calm"] == 0).to_numpy()
    false = rets[false_mask]
    false_cum = float((1 + false).prod() - 1) * 100 if len(false) else 0.0
    prec = float(df.loc[depm, "calm"].mean() * 100) if depm.sum() else np.nan
    by = {}
    for ty in TEST_YEARS:
        mm = (df["year"] == ty).to_numpy() & dep
        rr = rets[mm]
        by[ty] = float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0
    print(
        f"  {label:28s}: cum={cum:+7.2f}% n={int(depm.sum()):3d} "
        f"prec={prec:4.0f}% false_ret={false_cum:+7.2f}% kills={kills} "
        f"years={by}"
    )


def main() -> None:
    t0 = time.time()
    protocols = (
        ("SOLUSDT", 0.50, 0.02),
        ("ETHUSDT", 0.30, 0.02),
    )
    for symbol, er_enter, primary_re in protocols:
        print(f"\n=== {symbol} state-follow + re-anchor robustness ===", flush=True)
        df = load_base(symbol).sort_values("start").reset_index(drop=True)
        df1m = load_1m(symbol)
        dep = state_follow_mask(df, er_enter, 0.65)
        print("re-anchor sweep:")
        for re_pct in (0.015, 0.02, 0.025, 0.03, 0.035, 0.04):
            rets, _ = sim_reanchor(df, df1m, dep, re_pct)
            star = " <== primary" if abs(re_pct - primary_re) < 1e-9 else ""
            metrics(df, dep, rets, f"{re_pct*100:.1f}%{star}")
        rets, _ = sim_reanchor(df, df1m, dep, primary_re, use_early_stop=False)
        rets_stop, kills = sim_reanchor(df, df1m, dep, primary_re, use_early_stop=True)
        print("early-stop interaction:")
        metrics(df, dep, rets, "reanchor only")
        metrics(df, dep, rets_stop, "reanchor + early stop", kills)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
