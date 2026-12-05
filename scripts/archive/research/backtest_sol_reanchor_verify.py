"""Strict verification of the re-anchor breakthrough on SOL."""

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
    with open(os.path.join(ROOT, "output", "dataset_cache", "SOLUSDT.pkl"), "rb") as f:
        ds = pickle.load(f)
    rng_map = dict(zip(ds["start"], ds["rng72"]))
    df1m = load_1m("SOLUSDT")
    # session grid (3d cadence from 2020-09-20)
    start = pd.Timestamp("2020-09-20 00:00", tz=CN_TZ)
    sessions = []
    cur = start
    while cur + timedelta(days=3) <= df1m["ts_cn"].max():
        sessions.append(cur)
        cur += timedelta(days=3)
    print(f"sessions: {len(sessions)} ({time.time()-t0:.0f}s)")

    for re_pct in (0.005, 0.0075, 0.01, 0.015, 0.02):
        rets, fees, trips, nre = [], [], [], []
        for ws in sessions:
            sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=3))]
            if len(sub) < 500:
                continue
            rp = float(np.clip(rng_map.get(ws, 0.04), 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=re_pct, lock_levels=LOCK)
            rets.append(res["net_pnl_pct"] / 100.0)
            fees.append(res["fees"])
            trips.append(res["round_trips"])
            nre.append(res.get("n_reanchor", 0))
        rets = np.array(rets)
        m = np.array([s.year in TEST_YEARS for s in sessions])
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for y in TEST_YEARS:
            mm = np.array([s.year == y for s in sessions])
            rr = rets[mm]
            by[y] = round(float((1 + rr).prod() - 1) * 100, 2)
        print(f"reanchor={re_pct*100:.2f}%: blind={cum:+8.2f}% "
              f"avg_reanchor/session={np.mean(nre):.1f} "
              f"avg_trips/session={np.mean(trips):.0f} "
              f"total_fees=${sum(fees):,.0f} years={by}", flush=True)
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
