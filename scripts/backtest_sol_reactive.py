"""SOL: reactive grid (no entry prediction) vs oracle and ML.

Every 3-day session runs the reactive grid (breakout freeze + re-anchor).
No forecasting -- the engine responds to breakouts in real time.
Compare: all-sessions baseline (-91.8%), calm oracle (+315% blind), ML (+16.3%).

Usage:
  python scripts/backtest_sol_reactive.py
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
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from grid_reactive import run_reactive_grid  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)
CN_TZ = "Asia/Shanghai"


def load_cached(sym: str) -> pd.DataFrame:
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
    sol = load_cached("SOLUSDT").sort_values("start").reset_index(drop=True)
    df1m = load_1m("SOLUSDT")
    print(f"data ready ({time.time()-t0:.0f}s)")

    # baseline: all sessions with normal engine
    base_rets = []
    for _, r in sol.iterrows():
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) < 500:
            base_rets.append(0.0)
            continue
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                   FUNDING, stop_buffer=0.0, skip_band=0.25,
                                   funding_mode="both_pay", lock_levels=LOCK,
                                   disaster_buffer=0.06)
        base_rets.append(res["net_pnl_pct"] / 100.0)
    sol["base_ret"] = base_rets
    print(f"baseline all-sessions blind: {_blind(sol, 'base_ret'):+.2f}% "
          f"({time.time()-t0:.0f}s)")

    for brk in (0.02, 0.03, 0.04):
        for res in (0.005, 0.01):
            rets = []
            n_freeze = 0
            for _, r in sol.iterrows():
                sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
                if len(sub) < 500:
                    rets.append(0.0)
                    continue
                rp = float(np.clip(r["rng72"], 0.02, 0.06))
                res_ = run_reactive_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                         FUNDING, skip_band=0.25, funding_mode="both_pay",
                                         break_pct=brk, resume_pct=res, lock_levels=LOCK)
                rets.append(res_["net_pnl_pct"] / 100.0)
                if res_["round_trips"] == 0:
                    n_freeze += 1
            sol["re_ret"] = rets
            blind = _blind(sol, "re_ret")
            by = {y: round(_year(sol, "re_ret", y), 2) for y in TEST_YEARS}
            print(f"  break={brk*100:.0f}% resume={res*100:.1f}%: "
                  f"blind={blind:+7.2f}% years={by} flat_sessions={n_freeze}", flush=True)

    # reference: calm oracle (blind) from labels
    calm_ret = np.where(sol["calm"] == 1, sol["ret"], 0.0)
    sol["calm_ret"] = calm_ret
    print(f"\ncalm oracle blind: {_blind(sol, 'calm_ret'):+.2f}%")
    print(f"done in {time.time()-t0:.0f}s")


def _year(df: pd.DataFrame, col: str, y: int) -> float:
    m = df["year"] == y
    r = df.loc[m, col].to_numpy()
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def _blind(df: pd.DataFrame, col: str) -> float:
    m = df["year"].isin(TEST_YEARS)
    r = df.loc[m, col].to_numpy()
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


if __name__ == "__main__":
    main()
