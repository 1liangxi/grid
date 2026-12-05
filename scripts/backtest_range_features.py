# --- LOAD-BEARING despite the name ------------------------------
# Imported at MODULE IMPORT TIME by `live_trading/signals.py`.
# Removing, renaming or moving this file breaks the live engine, not just
# a research script: the import sits at the top of the importing module,
# unconditionally, after `scripts/` is added to `sys.path`. The name says
# 'backtest' because that is how it started, not because that is all it is.
#
# Declared in `scripts/check_doc_truth.py` (LIVE_SURFACE_IMPORTS and
# DYNAMIC_REQUIREMENTS); a new cross-boundary import fails CI.
# --------------------------------------------------------------
"""Range-semantic features: channel width/slope, crossings, boundary bounces.

The classic features (rng/ER/ATR/ADX) proxy volatility/trend but do NOT
measure "range" semantics: stable channel + repeated mid crossings + boundary
bounces.  Test these semantic features' discrimination of calm sessions.

Usage:
  python scripts/backtest_range_features.py
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES, TEST_YEARS, THRESHOLDS,
    add_funding_features, load_funding_series,
)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def load_1h(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    h = df.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return h


def range_semantic_features(df: pd.DataFrame, h: pd.DataFrame, n_hours: int = 72) -> pd.DataFrame:
    """Features measured over the trailing n_hours before each session start."""
    HH = h["high"].rolling(n_hours).max()
    LL = h["low"].rolling(n_hours).min()
    mid = (HH + LL) / 2
    close = h["close"]
    # channel width & slope (drift of HH and LL over time)
    ch_width = (HH - LL) / close
    hh_drift = HH.diff(24) / close  # 24h change in upper channel
    ll_drift = LL.diff(24) / close
    ch_slope = (hh_drift + ll_drift) / 2
    # position in channel
    ch_pos = (close - LL) / (HH - LL).replace(0, np.nan)
    # crossings of the channel midpoint (sign changes)
    above = (close > mid).astype(int)
    cross = above.diff().abs()
    n_cross = cross.rolling(n_hours).sum()
    # bounces: touches of HH/LL followed by reversal (close back inside)
    touch_hi = (h["high"] >= HH).astype(int)
    touch_lo = (h["low"] <= LL).astype(int)
    n_touch_hi = touch_hi.rolling(n_hours).sum()
    n_touch_lo = touch_lo.rolling(n_hours).sum()
    # mean reversion: avg |close - mid| / width
    dev = (close - mid).abs() / (HH - LL).replace(0, np.nan)
    mean_dev = dev.rolling(n_hours).mean()

    out = []
    for s in df["start"]:
        t = s.tz_convert("UTC") - timedelta(hours=1)
        out.append((
            float(ch_width.asof(t)), float(ch_slope.asof(t)), float(ch_pos.asof(t)),
            float(n_cross.asof(t)), float(n_touch_hi.asof(t)), float(n_touch_lo.asof(t)),
            float(mean_dev.asof(t)),
        ))
    return pd.DataFrame(out, columns=["ch_width", "ch_slope", "ch_pos",
                                      "n_cross", "n_touch_hi", "n_touch_lo", "mean_dev"])


def main() -> None:
    t0 = time.time()
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        btc = add_funding_features(load_cached("BTCUSDT"), load_funding_series("BTCUSDT"))
        idx = set(df["start"]).intersection(btc["start"])
        df = df[df["start"].isin(idx)].reset_index(drop=True)
        btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
        df["btc_rng72"] = btc["rng72"]
        df["btc_er5"] = btc["er5"]
        h = load_1h(sym)
        rf = range_semantic_features(df, h)
        df = pd.concat([df, rf], axis=1)
        blind = df[df["year"].isin((2023, 2024, 2025, 2026))]
        calm = blind["calm"] == 1
        trend = blind["calm"] == 0
        print(f"\n=== {sym}: range-semantic feature discrimination (blind) ===")
        for c in ("ch_width", "ch_slope", "ch_pos", "n_cross", "n_touch_hi", "n_touch_lo", "mean_dev"):
            mc, mt = blind.loc[calm, c].mean(), blind.loc[trend, c].mean()
            sc, st = blind.loc[calm, c].std(), blind.loc[trend, c].std()
            eff = (mc - mt) / max((sc + st) / 2, 1e-9)
            print(f"  {c:11s}: calm={mc:+.4f} trend={mt:+.4f} eff={eff:+.2f}")
        # ML: price+fund vs price+fund+semantic
        df = add_funding_features(df, load_funding_series(sym))
        df["btc_fnd_last"] = btc["fnd_last"]
        df["btc_fnd7"] = btc["fnd7_mean"]
        df["btc_fnd30"] = btc["fnd30_mean"]
        FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
        SEM = ["ch_width", "ch_slope", "ch_pos", "n_cross", "n_touch_hi", "n_touch_lo", "mean_dev"]
        sets = {
            "price+fund": FEATURES + FUND_ALL,
            "price+fund+sem": FEATURES + FUND_ALL + SEM,
            "sem only": SEM,
        }
        print(f"  --- ML walk-forward (blind 2023-26) ---")
        for label, feats in sets.items():
            dep_all = np.zeros(len(df), dtype=bool)
            precs = []
            for ty in TEST_YEARS:
                tr = df[df["year"] < ty]
                te = df[df["year"] == ty]
                keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
                Xtr = tr[keep].fillna(tr[keep].median())
                Xte = te[keep].fillna(tr[keep].median())
                mdl = HistGradientBoostingClassifier(
                    max_iter=300, learning_rate=0.05, max_depth=4,
                    min_samples_leaf=20, random_state=0)
                mdl.fit(Xtr, tr["calm"])
                best_thr, best_c = None, -10**9
                for thr in THRESHOLDS:
                    p_tr = mdl.predict_proba(Xtr)[:, 1]
                    d = overlay(tr, p_tr >= thr)
                    c = period_cum(tr, d, list(range(2020, ty)))
                    if c > best_c:
                        best_thr, best_c = thr, c
                p = mdl.predict_proba(Xte)[:, 1]
                deploy = p >= best_thr
                dep_all[np.flatnonzero((df["year"] == ty).to_numpy())[deploy]] = True
                precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
            dep = overlay(df, dep_all)
            cum = period_cum(df, dep, TEST_YEARS)
            print(f"    {label:16s}: blind={cum:+7.2f}% n={int(dep.sum()):3d} "
                  f"prec={np.nanmean(precs)*100:.0f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
