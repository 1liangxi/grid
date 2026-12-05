"""Verify grid capital utilisation: re-run engine on settled deployments."""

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

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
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
    sym = "BTCUSDT"
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    df1m = load_1m(sym)
    invs, maxs = [], []
    for _, r in df[df["year"].isin((2023, 2024))].iterrows():
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) < 500:
            continue
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                   FUNDING, stop_buffer=0.0, skip_band=0.25,
                                   funding_mode="both_pay", lock_levels=LOCK,
                                   disaster_buffer=0.06)
        invs.append(res["avg_inv_notional"] / CAP)
        maxs.append(res["max_inv_notional"] / CAP)
    invs, maxs = np.array(invs), np.array(maxs)
    print(f"BTC 2023-24 sessions: {len(invs)}")
    print(f"avg_inv_notional/CAP: mean {invs.mean()*100:.0f}%  median {np.median(invs)*100:.0f}%")
    print(f"max_inv_notional/CAP: mean {maxs.mean()*100:.0f}%  max {maxs.max()*100:.0f}%")
    print("-> grid notional occupation: avg ~(avg_inv + cash reserve); CAP is the "
          "total capital committed, so balance return = notional ret x leverage "
          "IF the grid uses full CAP notional at 1x.")


if __name__ == "__main__":
    main()
