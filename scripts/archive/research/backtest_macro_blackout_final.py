"""Final early-stop check for macro blackout candidates selected by the screen."""

from __future__ import annotations

import os
import sqlite3
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")


def load_events() -> np.ndarray:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT ts_utc FROM macro_events WHERE event_type IN ('CPI','FOMC','NFP')"
    ).fetchall()
    conn.close()
    return np.array([r[0] for r in rows], dtype="int64")


def make_masks(df: pd.DataFrame, events: np.ndarray) -> dict[str, np.ndarray]:
    start_ms = df["start"].dt.tz_convert("UTC").astype("int64") // 1_000_000
    future = np.full(len(df), np.inf)
    recent = np.full(len(df), np.inf)
    for i, s in enumerate(start_ms):
        delta = events - s
        f = delta[delta >= 0]
        r = -delta[delta < 0]
        if len(f):
            future[i] = f.min()
        if len(r):
            recent[i] = r.min()
    h_future = future / 3_600_000.0
    h_recent = recent / 3_600_000.0
    return {
        "future24": h_future <= 24,
        "around24": (h_future <= 24) | (h_recent <= 24),
        "future48": h_future <= 48,
        "around48": (h_future <= 48) | (h_recent <= 48),
        "recent24": h_recent <= 24,
    }


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> dict:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    years = {}
    for y in TEST_YEARS:
        idx = (df["year"] == y).to_numpy() & dep
        rr = rets[idx]
        years[y] = round(float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0, 2)
    return {"cum": cum, "false": false_cum, "n": int((dep & m).sum()), "years": years}


def main() -> None:
    btc = load_cached("BTCUSDT")
    events = load_events()
    for sym, min_hours, rm, er in (
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ):
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, df = sol_ml_deploy(df)
        else:
            raw, df = eth_cross_deploy(df)
            dep = raw & (df["pos10"] <= 0.90).to_numpy()
        masks = make_masks(df, events)
        print(f"\n=== {sym}: macro blackout final ===", flush=True)
        rets0 = early_returns_for_params(df, dep, sym, min_hours, rm, er)
        m0 = metrics(df, dep, rets0)
        print(
            f"  no_filter: cum={m0['cum']:+7.2f}% false={m0['false']:+7.2f}% "
            f"n={m0['n']} years={m0['years']}",
            flush=True,
        )
        for name, mask in masks.items():
            dep2 = dep & mask
            if dep2.sum() == 0:
                continue
            rets = early_returns_for_params(df, dep2, sym, min_hours, rm, er)
            m = metrics(df, dep2, rets)
            print(
                f"  {name:9s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
                f"n={m['n']} years={m['years']}",
                flush=True,
            )


if __name__ == "__main__":
    main()
