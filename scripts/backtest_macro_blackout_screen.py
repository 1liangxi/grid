"""Cheap macro-blackout screen for SOL/ETH, before running full early-stop resim."""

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
from backtest_identifiability_auc import prepare  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
WINDOWS_H = (6, 12, 24, 48)


def load_events(event_types: tuple[str, ...]) -> np.ndarray:
    conn = sqlite3.connect(DB)
    q = ",".join("?" for _ in event_types)
    rows = conn.execute(
        f"SELECT ts_utc FROM macro_events WHERE event_type IN ({q})",
        event_types,
    ).fetchall()
    conn.close()
    return np.array([r[0] for r in rows], dtype="int64")


def event_distances(starts: pd.Series, events_ms: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    start_ms = starts.dt.tz_convert("UTC").astype("int64") // 1_000_000
    future_dist = np.full(len(start_ms), np.inf)
    recent_dist = np.full(len(start_ms), np.inf)
    if len(events_ms) == 0:
        return future_dist, recent_dist
    for i, s in enumerate(start_ms):
        delta = events_ms - s
        future = delta[delta >= 0]
        recent = -delta[delta < 0]
        if len(future):
            future_dist[i] = float(future.min())
        if len(recent):
            recent_dist[i] = float(recent.min())
    return future_dist, recent_dist


def full_session_metrics(df: pd.DataFrame, dep: np.ndarray) -> dict:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = df["ret"].to_numpy()[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = df["ret"].to_numpy()[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    prec = float(df.loc[dep & m, "calm"].mean() * 100) if (dep & m).sum() else 0.0
    return {"cum": cum, "false": false_cum, "n": int((dep & m).sum()), "prec": prec}


def main() -> None:
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, df = sol_ml_deploy(df)
        else:
            raw, df = eth_cross_deploy(df)
            dep = raw & (df["pos10"] <= 0.90).to_numpy()

        events = load_events(("CPI", "FOMC", "NFP"))
        future_dist, recent_dist = event_distances(df["start"], events)
        future_h = future_dist / 3_600_000.0
        recent_h = recent_dist / 3_600_000.0
        print(f"\n=== {sym}: full-session macro blackout screen ===", flush=True)
        print("no_filter", full_session_metrics(df, dep), flush=True)
        for n in WINDOWS_H:
            future = future_h <= n  # event occurs <= n hours after session start
            recent = recent_h <= n  # event occurred <= n hours before session start
            around = future | recent
            for label, mask in (("future", future), ("recent", recent), ("around", around)):
                m = full_session_metrics(df, dep & mask)
                print(
                    f"{label}_{n:02d}h",
                    f"cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
                    f"n={m['n']} prec={m['prec']:.1f}%",
                    flush=True,
                )


if __name__ == "__main__":
    main()
