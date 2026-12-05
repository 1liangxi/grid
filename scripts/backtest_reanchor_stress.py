"""Re-anchor loss concentration and slippage stress test for SOL/ETH."""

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


def run_symbol(symbol: str, er_enter: float, slippage_bp: float) -> tuple[list[float], list[float]]:
    df = load_base(symbol).sort_values("start").reset_index(drop=True)
    df1m = load_1m(symbol)
    dep = state_follow_mask(df, er_enter)
    blind = np.isin(df["year"].to_numpy(), TEST_YEARS) & dep
    nets = []
    re_pnls = []
    maker = MAKER_FEE + slippage_bp / 10_000
    taker = TAKER_FEE + slippage_bp / 10_000
    for i in df.index[blind]:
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
            maker,
            taker,
            FUNDING,
            skip_band=0.25,
            funding_mode="both_pay",
            reanchor_pct=0.02,
            lock_levels=LOCK,
        )
        nets.append(float(res["net_pnl"]))
        re_pnls.append(float(res.get("reanchor_pnl", 0.0)))
    return nets, re_pnls


def concentration(re_pnls: list[float]) -> None:
    arr = np.array(re_pnls)
    losses = arr[arr < 0]
    total_loss = -losses.sum()
    top = np.sort(losses)[: min(10, len(losses))]
    share = -top.sum() / max(total_loss, 1e-9) * 100
    print(f"  reanchor sessions={len(arr)} negative={len(losses)} "
          f"total_reanchor_pnl={arr.sum():+.0f} total_loss={-total_loss:.0f}")
    for k in (1, 3, 5, 10):
        if k > len(top):
            continue
        head = top[:k]
        print(f"  top {k:2d} losses: {-head.sum():.0f} USD ({-head.sum()/max(total_loss,1e-9)*100:.0f}%)")
    print(f"  top10 share of all reanchor losses: {share:.0f}%")


def main() -> None:
    t0 = time.time()
    for symbol, er_enter in (("SOLUSDT", 0.50), ("ETHUSDT", 0.30)):
        print(f"\n=== {symbol} ===")
        nets, re_pnls = run_symbol(symbol, er_enter, 0)
        print("baseline:")
        print(f"  net={sum(nets):+.0f} USD  reanchor_pnl={sum(re_pnls):+.0f} USD")
        concentration(re_pnls)
        for bp in (5, 10, 20):
            nets_s, re_s = run_symbol(symbol, er_enter, bp)
            print(f"slippage +{bp}bp: net={sum(nets_s):+.0f} USD "
                  f"reanchor_pnl={sum(re_s):+.0f} USD")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
