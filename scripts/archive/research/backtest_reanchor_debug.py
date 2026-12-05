"""Debug: compare fixed vs re-anchor grid on one SOL session."""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import to_arrays, run_neutral_lockdown  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"


def main() -> None:
    with open(os.path.join(ROOT, "output", "dataset_cache", "SOLUSDT.pkl"), "rb") as f:
        ds = pickle.load(f)
    rng_map = dict(zip(ds["start"], ds["rng72"]))
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df1m = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='SOLUSDT' AND timeframe='1m' "
        "AND ts_utc >= 1577836800000 ORDER BY ts_utc", conn)
    conn.close()
    df1m["ts_utc"] = pd.to_datetime(df1m["ts_utc"], unit="ms", utc=True)
    df1m["ts_cn"] = df1m["ts_utc"].dt.tz_convert(CN_TZ)

    for ws in ds["start"]:
        if ws.year == 2023:
            break
    sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=3))]
    rp = float(np.clip(rng_map[ws], 0.02, 0.06))
    print(f"session {ws}, rp={rp:.3f}, "
          f"move={(sub['close'].iloc[-1]/sub['close'].iloc[0]-1)*100:+.1f}%")
    r1 = run_neutral_lockdown(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
                              stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
                              lock_levels=LOCK, disaster_buffer=0.06)
    r2 = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
                           skip_band=0.25, funding_mode="both_pay",
                           reanchor_pct=0.005, lock_levels=LOCK)
    r3 = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
                           skip_band=0.25, funding_mode="both_pay",
                           reanchor_pct=0.01, lock_levels=LOCK)
    print(f"fixed       : ret={r1['net_pnl_pct']:+.2f}% trips={r1['round_trips']} "
          f"fees=${r1['fees']:.0f}")
    print(f"reanchor0.5%: ret={r2['net_pnl_pct']:+.2f}% trips={r2['round_trips']} "
          f"nre={r2.get('n_reanchor')} fees=${r2['fees']:.0f}")
    print(f"reanchor1.0%: ret={r3['net_pnl_pct']:+.2f}% trips={r3['round_trips']} "
          f"nre={r3.get('n_reanchor')} fees=${r3['fees']:.0f}")


if __name__ == "__main__":
    main()
