"""SOL: state-following (rolling causal) + re-anchor execution.

Mirrors the ETH breakthrough (state-follow + reanchor).  SOL previously only
tested state-follow with FIXED grid (-6.7%) and ML-entry with reanchor
(+9.95%); the state-follow + reanchor combination is untested.

Usage:
  python scripts/backtest_sol_statefollow_exec.py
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


def load(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def main() -> None:
    t0 = time.time()
    df = load("SOLUSDT").sort_values("start").reset_index(drop=True)
    roll_lo = df["sess_rng"].rolling(52, min_periods=20).quantile(0.25).shift(1)
    roll_hi = df["sess_rng"].rolling(52, min_periods=20).quantile(0.60).shift(1)

    def state_machine_df(er_enter: float, er_exit: float) -> np.ndarray:
        n = len(df)
        deploy = np.zeros(n, dtype=bool)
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
            deploy[i] = active
        return deploy

    df1m = load_1m("SOLUSDT")

    def sim_dep(dep: np.ndarray, re_pct: float) -> np.ndarray:
        dep_idx = df.index[dep]
        rets = np.zeros(len(df))
        for i in dep_idx:
            r = df.loc[i]
            sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
            if len(sub) < 500:
                continue
            rp = float(np.clip(r["rng72"], 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=re_pct, lock_levels=LOCK)
            rets[i] = res["net_pnl_pct"] / 100.0
        return rets

    def blind_of(rets: np.ndarray, dep: np.ndarray) -> tuple[float, dict]:
        m = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (df["year"] == ty).to_numpy() & dep
            rr = rets[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        return cum, by

    # state-follow + fixed grid baseline
    dep = state_machine_df(0.30, 0.65)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep
    r = df["ret"].to_numpy()[m]
    print(f"state-follow fixed-grid blind: {float((1+r).prod()-1)*100:+.2f}% "
          f"n={int(dep.sum())}")

    print("=== state-follow + reanchor ===")
    for er_in in (0.30, 0.50, 0.70):
        dep = state_machine_df(er_in, 0.65)
        for re_pct in (0.02, 0.03, 0.04):
            rets = sim_dep(dep, re_pct)
            cum, by = blind_of(rets, dep)
            print(f"  er_in={er_in:.2f} reanchor={re_pct*100:.0f}%: "
                  f"blind={cum:+7.2f}% n={int(dep.sum()):3d} years={by}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
