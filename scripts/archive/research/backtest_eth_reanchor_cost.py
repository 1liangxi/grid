"""Check ETH state-follow+reanchor implementation cost (fees, reanchor freq)."""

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


def main() -> None:
    t0 = time.time()
    with open(os.path.join(ROOT, "output", "dataset_cache", "ETHUSDT.pkl"), "rb") as f:
        df = pickle.load(f)
    df = df.sort_values("start").reset_index(drop=True)
    roll_lo = df["sess_rng"].rolling(52, min_periods=20).quantile(0.25).shift(1)
    roll_hi = df["sess_rng"].rolling(52, min_periods=20).quantile(0.60).shift(1)
    deploy = np.zeros(len(df), dtype=bool)
    active = False
    for i in range(1, len(df)):
        p = df.iloc[i - 1]
        lo, hi = roll_lo.iloc[i - 1], roll_hi.iloc[i - 1]
        if np.isnan(lo) or np.isnan(hi):
            active = False
        elif active:
            if p["sess_rng"] > hi * 1.25 or p["sess_er"] > 0.65:
                active = False
        else:
            if lo <= p["sess_rng"] <= hi and p["sess_er"] < 0.30:
                active = True
        deploy[i] = active
    dep_idx = df.index[deploy]

    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df1m = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='ETHUSDT' AND timeframe='1m' "
        "AND ts_utc >= 1577836800000 ORDER BY ts_utc", conn)
    conn.close()
    df1m["ts_utc"] = pd.to_datetime(df1m["ts_utc"], unit="ms", utc=True)
    df1m["ts_cn"] = df1m["ts_utc"].dt.tz_convert(CN_TZ)

    for pct in (0.02, 0.035):
        nre_all, fees_all, trips_all = [], [], []
        for i in dep_idx:
            r = df.loc[i]
            sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
            if len(sub) < 500:
                continue
            rp = float(np.clip(r["rng72"], 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=pct, lock_levels=LOCK)
            nre_all.append(res.get("n_reanchor", 0))
            fees_all.append(res["fees"])
            trips_all.append(res["round_trips"])
        n = len(nre_all)
        print(f"\nreanchor={pct*100:.1f}%: simulated {n} sessions")
        print(f"  avg reanchor/session: {np.mean(nre_all):.1f}  max: {max(nre_all)}")
        print(f"  avg trips/session: {np.mean(trips_all):.0f}")
        print(f"  total fees: ${sum(fees_all):,.0f} ({sum(fees_all)/CAP*100:.1f}% of capital)")
        print(f"  avg reanchor every {4320/np.mean(nre_all):.0f} min during deployment")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
