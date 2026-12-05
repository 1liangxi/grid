"""Test causal price-action structure features for entry and partial path."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402
from backtest_new_features_auc import auc_for, load_1h  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def price_action_at(h: pd.DataFrame, cutoff: pd.Timestamp, n: int = 72) -> dict[str, float]:
    win = h[h.index <= cutoff].tail(n)
    if len(win) < 24:
        return {}
    high = win["high"]
    low = win["low"]
    close = win["close"]
    hh = high.max()
    ll = low.min()
    last = close.iloc[-1]
    pos = (last - ll) / (hh - ll) if hh > ll else np.nan

    swing_highs = []
    swing_lows = []
    for i in range(1, len(win) - 1):
        if high.iloc[i] > high.iloc[i - 1] and high.iloc[i] > high.iloc[i + 1]:
            swing_highs.append(i)
        if low.iloc[i] < low.iloc[i - 1] and low.iloc[i] < low.iloc[i + 1]:
            swing_lows.append(i)

    trend_highs = np.nan
    trend_lows = np.nan
    if len(swing_highs) >= 2:
        trend_highs = float(high.iloc[swing_highs[-1]] > high.iloc[swing_highs[-2]])
    if len(swing_lows) >= 2:
        trend_lows = float(low.iloc[swing_lows[-1]] > low.iloc[swing_lows[-2]])

    inside = ((high <= high.shift(1)) & (low >= low.shift(1))).fillna(False)
    inside_ratio = float(inside.tail(n).mean())
    rng12 = (high.tail(12).max() - low.tail(12).min()) / last if len(win) >= 12 else np.nan
    rng72 = (hh - ll) / last
    squeeze = rng12 / rng72 if rng72 else np.nan

    # Alternation of swing extremes: chronological mix of highs/lows.
    events = sorted(
        [(i, 1) for i in swing_highs] + [(i, -1) for i in swing_lows]
    )
    swings = 0
    prev = None
    for _, kind in events:
        if prev is not None and kind != prev:
            swings += 1
        prev = kind

    return {
        "pa_swing_highs": float(len(swing_highs)),
        "pa_swing_lows": float(len(swing_lows)),
        "pa_swing_alt": float(swings),
        "pa_trend_highs": trend_highs,
        "pa_trend_lows": trend_lows,
        "pa_pos": pos,
        "pa_inside_ratio": inside_ratio,
        "pa_squeeze": squeeze,
        "pa_rng12": rng12,
        "pa_rng72": rng72,
    }


def entry_features(symbol: str) -> pd.DataFrame:
    base = load_base(symbol)
    h = load_1h(symbol)
    rows = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        rows.append(price_action_at(h, cutoff))
    return pd.DataFrame(rows, index=base.index)


def partial_features(symbol: str, horizons: tuple[int, ...]) -> dict[int, pd.DataFrame]:
    base = load_base(symbol)
    h = load_1h(symbol)
    out = {}
    for hh in horizons:
        rows = []
        for start in base["start"]:
            cutoff = (start + timedelta(hours=hh)).tz_convert("UTC")
            rows.append(price_action_at(h, cutoff))
        out[hh] = pd.DataFrame(rows, index=base.index)
    return out


def main() -> None:
    t0 = time.time()
    horizons = (6, 12, 24)
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        ef = entry_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), ef], axis=1)
        base_feats = FEATURES + FUND_ALL
        entry_feats = base_feats + list(ef.columns)
        print(f"\n=== {sym}: entry price-action ===", flush=True)
        for label in ("calm", "profit"):
            b = auc_for(df, base_feats, label)
            n = auc_for(df, entry_feats, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"+PA AUC={n['auc']:.3f} top20={n['top20']:.0f}%"
            )

        pf = partial_features(sym, horizons)
        print("  partial price-action:", flush=True)
        for hh in horizons:
            part = pf[hh].reset_index(drop=True)
            part.columns = [f"p{hh}_{c}" for c in part.columns]
            df2 = pd.concat([df.reset_index(drop=True), part], axis=1)
            base_part = [f"p{hh}_rng", f"p{hh}_ret", f"p{hh}_er", f"p{hh}_rng_ratio", f"p{hh}_rng_remaining_ratio"]
            pa_part = [f"p{hh}_{c}" for c in ef.columns if c.startswith("pa_")]
            # Existing partial features are not in df2; build only PA comparison on their own.
            for label in ("calm", "profit"):
                r = auc_for(df2, pa_part, label)
                print(
                    f"    {hh}h {label:6s}: PA-only AUC={r['auc']:.3f} "
                    f"top20={r['top20']:.0f}%"
                )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
