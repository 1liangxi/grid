"""ETH cross+stable entry + re-anchor execution (protect 2025)."""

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
from backtest_range_features import range_semantic_features, load_1h  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"
TEST_YEARS = (2023, 2024, 2025, 2026)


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
    sym = "ETHUSDT"
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    h = load_1h(sym)
    sem = range_semantic_features(df, h)
    df = pd.concat([df, sem], axis=1)
    for c in ("n_cross", "ch_slope"):
        df[f"{c}_q"] = df[c].rolling(52, min_periods=20).rank(pct=True).shift(1)
    dep_mask = (df["n_cross_q"] >= 0.6) & (df["ch_slope_q"] <= 0.4)
    dep_idx = df.index[dep_mask]
    print(f"cross+stable deploys: {len(dep_idx)} sessions")

    df1m = load_1m(sym)
    # fixed-grid baseline
    m = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep_mask.to_numpy()
    r = df["ret"].to_numpy()[m]
    print(f"fixed-grid: blind={float((1+r).prod()-1)*100:+.2f}%")

    for re_pct in (0.015, 0.02, 0.025, 0.03, 0.035):
        rets = df["ret"].to_numpy().copy()
        for i in dep_idx:
            r_ = df.loc[i]
            sub = df1m[(df1m["ts_cn"] >= r_["start"]) & (df1m["ts_cn"] < r_["start"] + timedelta(days=3))]
            if len(sub) < 500:
                continue
            rp = float(np.clip(r_["rng72"], 0.02, 0.06))
            res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                    FUNDING, skip_band=0.25, funding_mode="both_pay",
                                    reanchor_pct=re_pct, lock_levels=LOCK)
            rets[i] = res["net_pnl_pct"] / 100.0
        m = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep_mask.to_numpy()
        r = rets[m]
        cum = float((1 + r).prod() - 1) * 100
        by = {}
        for ty in TEST_YEARS:
            mm = (df["year"] == ty).to_numpy() & dep_mask.to_numpy()
            rr = rets[mm]
            by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
        print(f"reanchor={re_pct*100:.1f}%: blind={cum:+7.2f}% years={by}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
