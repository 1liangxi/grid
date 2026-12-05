"""Quantify re-anchor cost: fees per re-anchor, worst sessions, slippage impact."""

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
    mask = ((df["n_cross_q"] >= 0.6) & (df["ch_slope_q"] <= 0.4)).to_numpy()
    unid = ~mask
    df1m = load_1m(sym)

    rows = []
    for i in np.flatnonzero(unid):
        r = df.iloc[i]
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) < 500:
            continue
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                FUNDING, skip_band=0.25, funding_mode="both_pay",
                                reanchor_pct=0.02, lock_levels=LOCK)
        rows.append((r["start"], res.get("n_reanchor", 0), res["fees"],
                     res["round_trips"], res["net_pnl_pct"], res.get("n_buys", 0),
                     res.get("n_sells", 0), res.get("reanchor_pnl", 0)))
    d = pd.DataFrame(rows, columns=["start", "n_re", "fees", "trips", "ret",
                                    "n_buys", "n_sells", "re_pnl"])
    print(f"unidentified sessions: {len(d)}")
    print(f"total re-anchors: {int(d['n_re'].sum())}")
    print(f"total fees: ${d['fees'].sum():,.0f}")
    print(f"avg fee per re-anchor: ${d['fees'].sum()/max(d['n_re'].sum(),1):.2f} "
          f"({d['fees'].sum()/max(d['n_re'].sum(),1)/CAP*100:.4f}% of capital)")
    print(f"avg trips per session: {d['trips'].mean():.1f}")
    print(f"\n=== RE-ANCHOR INVENTORY P&L (the user's key question) ===")
    tot_re_pnl = d["re_pnl"].sum()
    print(f"total re-anchor close pnl: ${tot_re_pnl:,.0f} "
          f"({tot_re_pnl/CAP*100:.1f}% of capital)")
    print(f"avg pnl per re-anchor: ${tot_re_pnl/max(d['n_re'].sum(),1):.2f}")
    print(f"avg pnl per session: ${tot_re_pnl/len(d):.0f} "
          f"({tot_re_pnl/len(d)/CAP*100:.2f}% of capital)")
    print(f"fees: ${d['fees'].sum():,.0f}")
    print(f"total net pnl: ${(d['ret'].sum()/100*CAP):,.0f}")
    print(f"gross pnl (net + re_pnl): ${((d['ret'].sum()/100*CAP) - tot_re_pnl):,.0f}")

    print("\n=== worst 8 sessions by re-anchor count ===")
    worst = d.nlargest(8, "n_re")
    for _, r in worst.iterrows():
        print(f"  {r['start'].strftime('%Y-%m-%d')}: re={int(r['n_re']):3d} "
              f"fees=${r['fees']:7.1f} trips={int(r['trips']):3d} ret={r['ret']:+.2f}%")

    print("\n=== slippage impact (worst session 222 re-anchors) ===")
    worst_s = d.nlargest(1, "n_re").iloc[0]
    for slip in (0.0001, 0.0005, 0.001, 0.002):
        # each re-anchor closes inventory ~ up to n_levels*q notional
        est = worst_s["n_re"] * slip * CAP * 0.5  # assume avg 50% capital moved
        print(f"  slip {slip*100:.2f}%: est cost ${est:,.0f} "
              f"({est/CAP*100:.1f}% of capital) on worst session")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
