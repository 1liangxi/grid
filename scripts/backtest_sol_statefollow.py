"""SOL state-following: lagged range confirmation + trend-exit, no forecasting.

State machine over 3-day sessions:
  flat  -> active : previous session was range-like (amp in band & ER low)
  active -> flat  : previous session showed trend (amp > cap or ER high)
Deploy sessions while active, using the pre-simulated grid return.
This is NOT prediction -- it confirms the current regime from completed data
and rides its persistence, exiting on confirmed trend.

Pre-registered bands (adaptive percentile-based) and a small sensitivity set.

Usage:
  python scripts/backtest_sol_statefollow.py
"""

from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def load(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def state_machine(df: pd.DataFrame, amp_lo: float, amp_hi: float,
                  er_enter: float, er_exit: float) -> tuple[np.ndarray, np.ndarray]:
    """Return (deploy_mask, state_per_session)."""
    n = len(df)
    deploy = np.zeros(n, dtype=bool)
    state = np.zeros(n, dtype=int)  # 0 flat, 1 active
    active = False
    for i in range(1, n):
        p = df.iloc[i - 1]  # previous (completed) session
        rng, er = p["sess_rng"], p["sess_er"]
        if active:
            if rng > amp_hi or er > er_exit:
                active = False
        else:
            if amp_lo <= rng <= amp_hi and er < er_enter:
                active = True
        deploy[i] = active
        state[i] = 1 if active else 0
    return deploy, state


def blind_cum(df: pd.DataFrame, dep: np.ndarray) -> tuple[float, dict]:
    m = np.isin(df["year"].to_numpy(), (2023, 2024, 2025, 2026))
    r = np.where(m & dep, df["ret"].to_numpy(), 0.0)[m]
    cum = float((1 + r).prod() - 1) * 100
    by = {}
    for y in (2023, 2024, 2025, 2026):
        mm = (df["year"] == y).to_numpy() & dep
        rr = np.where(mm, df["ret"].to_numpy(), 0.0)[mm]
        by[y] = round(float((1 + rr).prod() - 1) * 100, 2)
    return cum, by


def main() -> None:
    t0 = time.time()
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = load(sym).sort_values("start").reset_index(drop=True)
        print(f"\n=== {sym} state-following ===")
        # adaptive bands from the coin's own distribution
        rng_lo = float(df["sess_rng"].quantile(0.25))
        rng_hi = float(df["sess_rng"].quantile(0.60))
        print(f"  adaptive amp band [{rng_lo:.3f}, {rng_hi:.3f}]")
        for amp_hi, er_exit in ((rng_hi, 0.50), (rng_hi, 0.65), (rng_hi * 1.25, 0.50),
                                (rng_hi * 1.25, 0.65)):
            dep, st = state_machine(df, rng_lo, amp_hi, 0.30, er_exit)
            cum, by = blind_cum(df, dep)
            n_active = int(st.sum())
            print(f"  amp_hi={amp_hi:.3f} er_exit={er_exit}: blind={cum:+7.2f}% "
                  f"active_sessions={n_active} years={by}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
