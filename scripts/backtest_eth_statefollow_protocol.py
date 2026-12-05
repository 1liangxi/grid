"""Clean ETH state-follow + re-anchor reproduction.

Fixed entry protocol:
  * rolling 52-session amplitude quantiles, shifted one session (causal)
  * enter when lower_quantile <= previous session range <= upper_quantile
    and previous session ER < 0.30
  * exit when previous session range > upper_quantile * 1.25
    or previous session ER > 0.65

Execution:
  * re-anchor grid with 10 levels, lock levels 6, skip band 0.25
  * primary re-anchor = 2.0%
  * robustness table = 1.5% / 2.0% / 2.5% / 3.0% / 3.5%

Blind-test years: 2023, 2024, 2025, 2026.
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

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import to_arrays  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"
TEST_YEARS = (2023, 2024, 2025, 2026)

ER_ENTER = 0.30
ER_EXIT = 0.65
AMP_EXIT_MULT = 1.25
REANCHOR_PRIMARY = 0.02
REANCHOR_SWEEP = (0.015, 0.02, 0.025, 0.03, 0.035)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn,
        params=(sym,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def state_follow_mask(df: pd.DataFrame) -> np.ndarray:
    roll_lo = df["sess_rng"].rolling(52, min_periods=20).quantile(0.25).shift(1)
    roll_hi = df["sess_rng"].rolling(52, min_periods=20).quantile(0.60).shift(1)
    n = len(df)
    deploy = np.zeros(n, dtype=bool)
    active = False
    for i in range(1, n):
        p = df.iloc[i - 1]
        rng = p["sess_rng"]
        er = p["sess_er"]
        lo = roll_lo.iloc[i - 1]
        hi = roll_hi.iloc[i - 1]
        if np.isnan(lo) or np.isnan(hi):
            active = False
        elif active:
            if rng > hi * AMP_EXIT_MULT or er > ER_EXIT:
                active = False
        else:
            if lo <= rng <= hi and er < ER_ENTER:
                active = True
        deploy[i] = active
    return deploy


def simulate_reanchor(df: pd.DataFrame, df1m: pd.DataFrame, dep: np.ndarray, re_pct: float) -> np.ndarray:
    rets = df["ret"].to_numpy().copy()
    dep_idx = df.index[dep]
    for i in dep_idx:
        r = df.loc[i]
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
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
            reanchor_pct=re_pct,
            lock_levels=LOCK,
        )
        rets[i] = res["net_pnl_pct"] / 100.0
    return rets


def blind_metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> dict:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep
    r = rets[m]
    by = {}
    for ty in TEST_YEARS:
        mm = (df["year"] == ty).to_numpy() & dep
        rr = rets[mm]
        by[ty] = float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0
    return {
        "cum": float((1 + r).prod() - 1) * 100 if len(r) else 0.0,
        "n": int(dep.sum()),
        "n2026": int((dep & (df["year"] == 2026).to_numpy()).sum()),
        "by": by,
    }


def main() -> None:
    t0 = time.time()
    sym = "ETHUSDT"
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    df1m = load_1m(sym)
    dep = state_follow_mask(df)

    fixed = blind_metrics(df, dep, df["ret"].to_numpy())
    print(
        f"state-follow fixed grid: {fixed['cum']:+7.2f}% "
        f"n={fixed['n']} n2026={fixed['n2026']} years={fixed['by']}",
        flush=True,
    )

    print("\nre-anchor sweep:", flush=True)
    for re_pct in REANCHOR_SWEEP:
        rets = simulate_reanchor(df, df1m, dep, re_pct)
        m = blind_metrics(df, dep, rets)
        star = " <== primary" if abs(re_pct - REANCHOR_PRIMARY) < 1e-9 else ""
        print(
            f"  {re_pct*100:4.1f}%: {m['cum']:+7.2f}% "
            f"n={m['n']:3d} n2026={m['n2026']:2d} years={m['by']}{star}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
