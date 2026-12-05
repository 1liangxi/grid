"""SOL-specific signal: ETH/BTC ratio behaviour as a calm predictor.

Hypothesis: ETH ranges often show up as a flat ETH/BTC ratio, even when ETH
absolute price moves.  Test per-3d-session ratio features (causal: prior
session) for calm discrimination, then walk-forward ML.

Usage:
  python scripts/backtest_sol_ratio.py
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    TEST_YEARS, THRESHOLDS,
    add_funding_features, load_funding_series,
)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def ratio_features(df: pd.DataFrame) -> pd.DataFrame:
    """Prior-session ETH/BTC ratio ER and range (causal)."""
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    eth = pd.read_sql_query(
        "SELECT ts_utc, close FROM candles WHERE market='perp' AND symbol='ETHUSDT' "
        "AND timeframe='1m' AND ts_utc >= 1577836800000 ORDER BY ts_utc", conn)
    btc = pd.read_sql_query(
        "SELECT ts_utc, close FROM candles WHERE market='perp' AND symbol='BTCUSDT' "
        "AND timeframe='1m' AND ts_utc >= 1577836800000 ORDER BY ts_utc", conn)
    conn.close()
    for x in (eth, btc):
        x["ts_utc"] = pd.to_datetime(x["ts_utc"], unit="ms", utc=True)
    eth = eth.set_index("ts_utc")["close"].resample("1h").last().dropna()
    btc = btc.set_index("ts_utc")["close"].resample("1h").last().dropna()
    ratio = (eth / btc).dropna()
    lr = np.log(ratio / ratio.shift(1))

    out = []
    for s in df["start"]:
        s_utc = s.tz_convert("UTC")
        lo = s_utc - timedelta(days=3)
        w = ratio[(ratio.index >= lo) & (ratio.index < s_utc)]
        lrw = lr[(lr.index >= lo) & (lr.index < s_utc)].dropna()
        if len(w) < 40 or len(lrw) < 20:
            out.append((np.nan, np.nan, np.nan, np.nan))
            continue
        er = float(abs(lrw.sum()) / lrw.abs().sum()) if lrw.abs().sum() > 0 else 0.0
        rng = float((w.max() - w.min()) / w.iloc[0])
        trend = float(lr.rolling(24).sum().iloc[ratio.index.searchsorted(s_utc) - 1]) \
            if ratio.index.searchsorted(s_utc) > 0 else np.nan
        out.append((er, rng, trend, float(lrw.mean())))
    return pd.DataFrame(out, columns=["r_er", "r_rng", "r_trend24", "r_drift"])


def main() -> None:
    t0 = time.time()
    eth = load_cached("SOLUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(eth["start"]).intersection(btc["start"])
    eth = eth[eth["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    eth["btc_rng72"] = btc["rng72"]
    eth["btc_er5"] = btc["er5"]
    eth["btc_fnd7"] = btc["fnd7_mean"]
    eth["btc_fnd30"] = btc["fnd30_mean"]
    rf = ratio_features(eth)
    eth = pd.concat([eth, rf], axis=1)
    print(f"ratio features built ({time.time()-t0:.0f}s)")

    calm = eth[eth["calm"] == 1]
    trend = eth[eth["calm"] == 0]
    print("\n=== ratio feature discrimination ===")
    for c in ("r_er", "r_rng", "r_trend24", "r_drift"):
        mc, mt = calm[c].mean(), trend[c].mean()
        sc, st = calm[c].std(), trend[c].std()
        eff = (mc - mt) / max((sc + st) / 2, 1e-9)
        print(f"  {c:10s}: calm={mc:+.4f} trend={mt:+.4f} eff={eff:+.2f}")

    RATIO = ["r_er", "r_rng", "r_trend24", "r_drift"]
    sets = {
        "price only": FEATURES,
        "price+ratio": FEATURES + RATIO,
        "ratio only": RATIO,
        "price+fund+ratio": FEATURES + RATIO + [
            "fnd7_mean", "fnd7_std", "fnd7_abs", "btc_fnd7", "btc_fnd30"],
    }
    print("\n=== ETH walk-forward (blind 2023-2026) ===")
    for label, feats in sets.items():
        dep_all = np.zeros(len(eth), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = eth[eth["year"] < ty]
            te = eth[eth["year"] == ty]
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
            dep_all[np.flatnonzero((eth["year"] == ty).to_numpy())[deploy]] = True
            precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(eth, dep_all)
        cum = period_cum(eth, dep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            m = (eth["year"] == ty).to_numpy() & dep
            r = np.where(m, eth["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  {label:18s}: cum={cum:+.2f}% n={int(dep.sum())} "
              f"prec={np.nanmean(precs)*100:.0f}% 2023={by[0]:+.1f}% 2024={by[1]:+.1f}% "
              f"2025={by[2]:+.1f}% 2026={by[3]:+.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
