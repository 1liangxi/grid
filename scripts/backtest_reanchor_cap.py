"""Test max_reanchors cap for SOL/ETH state-follow + reanchor 2%."""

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


def state_follow_mask(df: pd.DataFrame, er_enter: float) -> np.ndarray:
    roll_lo = df["sess_rng"].rolling(52, min_periods=20).quantile(0.25).shift(1)
    roll_hi = df["sess_rng"].rolling(52, min_periods=20).quantile(0.60).shift(1)
    dep = np.zeros(len(df), dtype=bool)
    active = False
    for i in range(1, len(df)):
        p = df.iloc[i - 1]
        rng, er = p["sess_rng"], p["sess_er"]
        lo, hi = roll_lo.iloc[i - 1], roll_hi.iloc[i - 1]
        if np.isnan(lo) or np.isnan(hi):
            active = False
        elif active:
            if rng > hi * 1.25 or er > 0.65:
                active = False
        else:
            if lo <= rng <= hi and er < er_enter:
                active = True
        dep[i] = active
    return dep


def simulate(df: pd.DataFrame, df1m: pd.DataFrame, dep: np.ndarray, max_re: int | None) -> np.ndarray:
    rets = df["ret"].to_numpy().copy()
    for i in df.index[dep]:
        r = df.loc[i]
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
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
            reanchor_pct=0.02,
            lock_levels=LOCK,
            max_reanchors=max_re,
        )
        rets[i] = res["net_pnl_pct"] / 100.0
    return rets


def main() -> None:
    t0 = time.time()
    for symbol, er_enter in (("SOLUSDT", 0.50), ("ETHUSDT", 0.30)):
        print(f"\n=== {symbol} reanchor cap test ===")
        df = load_base(symbol).sort_values("start").reset_index(drop=True)
        df1m = load_1m(symbol)
        dep = state_follow_mask(df, er_enter)
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        for max_re in (None, 5, 10, 15, 20):
            rets = simulate(df, df1m, dep, max_re)
            r = rets[m & dep]
            cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
            false_mask = (m & dep) & (df["calm"] == 0).to_numpy()
            fr = rets[false_mask]
            false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
            print(f"  max_re={str(max_re):4s}: cum={cum:+7.2f}% false_ret={false_cum:+7.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
