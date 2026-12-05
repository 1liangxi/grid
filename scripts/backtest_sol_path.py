"""SOL: price-path-shape features to separate missed calm from trend.

Stats (rng/ER/ATR) failed to separate the 132 missed calm sessions from trend.
Path features measure the SHAPE of price movement: turn frequency, zigzag
counts, path redundancy, oscillation around a pivot.  These are orthogonal to
classic stats and closer to "tradable oscillation".

Features (causal, prior 3d session):
  p_turns    : sign-change count of 1h log returns (direction reversals)
  p_zigzag   : reversals of magnitude >= 0.5%
  p_path_ratio: sum|lr| / |sum lr|  (path redundancy, ER inverse flavour)
  p_cross    : crossings of the prior-3d midpoint
  p_er1, p_er2: 1d/2d efficiency ratios
  p_ret_abs  : |3d net return|

Usage:
  python scripts/backtest_sol_path.py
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
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def path_features(df: pd.DataFrame) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    raw = pd.read_sql_query(
        "SELECT ts_utc, close FROM candles WHERE market='perp' AND symbol='SOLUSDT' "
        "AND timeframe='1m' AND ts_utc >= 1577836800000 ORDER BY ts_utc", conn)
    conn.close()
    raw["ts_utc"] = pd.to_datetime(raw["ts_utc"], unit="ms", utc=True)
    h = raw.set_index("ts_utc")["close"].resample("1h").last().dropna()
    lr = np.log(h / h.shift(1))
    out = []
    for s in df["start"]:
        s_utc = s.tz_convert("UTC")
        lo = s_utc - timedelta(days=3)
        w = h[(h.index >= lo) & (h.index < s_utc)]
        lrw = lr[(lr.index >= lo) & (lr.index < s_utc)].dropna()
        if len(w) < 40 or len(lrw) < 20:
            out.append((np.nan,) * 8)
            continue
        sign = np.sign(lrw.to_numpy())
        turns = int(np.sum(sign[1:] != sign[:-1]))
        # zigzag: reversals after >=0.5% cumulative move
        cum = 0.0
        zz = 0
        for v in lrw.to_numpy():
            cum += v
            if abs(cum) >= 0.005:
                zz += 1
                cum = 0.0
        path_ratio = float(lrw.abs().sum() / abs(lrw.sum())) if lrw.sum() != 0 else 0.0
        mid = (w.max() + w.min()) / 2
        cross = int(((w[:-1] - mid) * (w[1:] - mid) < 0).sum())
        lr1 = np.log(w / w.shift(1)).dropna()
        er1 = float(abs(lr1.rolling(24).sum().iloc[-1]) / lr1.abs().rolling(24).sum().iloc[-1]) \
            if len(lr1) >= 24 else np.nan
        er2 = float(abs(lrw.sum()) / lrw.abs().sum()) if lrw.abs().sum() > 0 else 0.0
        ret_abs = float(abs(w.iloc[-1] / w.iloc[0] - 1))
        out.append((turns, zz, path_ratio, cross, er1, er2, ret_abs, float(len(lrw))))
    return pd.DataFrame(out, columns=["p_turns", "p_zigzag", "p_path_ratio",
                                      "p_cross", "p_er1", "p_er2", "p_ret_abs", "p_n"])


def main() -> None:
    t0 = time.time()
    sol = load_cached("SOLUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(sol["start"]).intersection(btc["start"])
    sol = sol[sol["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    sol["btc_rng72"] = btc["rng72"]
    sol["btc_er5"] = btc["er5"]
    sol["btc_fnd_last"] = btc["fnd_last"]
    sol["btc_fnd7"] = btc["fnd7_mean"]
    sol["btc_fnd30"] = btc["fnd30_mean"]
    pf = path_features(sol)
    sol = pd.concat([sol, pf], axis=1)
    print(f"path features built ({time.time()-t0:.0f}s)")

    # discrimination on blind period
    blind = sol[sol["year"].isin(TEST_YEARS)]
    calm = blind["calm"] == 1
    trend = blind["calm"] == 0
    print("\n=== path feature discrimination (blind) ===")
    for c in ("p_turns", "p_zigzag", "p_path_ratio", "p_cross", "p_er1", "p_er2", "p_ret_abs"):
        mc, mt = blind.loc[calm, c].mean(), blind.loc[trend, c].mean()
        sc, st = blind.loc[calm, c].std(), blind.loc[trend, c].std()
        eff = (mc - mt) / max((sc + st) / 2, 1e-9)
        print(f"  {c:12s}: calm={mc:+.3f} trend={mt:+.3f} eff={eff:+.2f}")

    PATH = ["p_turns", "p_zigzag", "p_path_ratio", "p_cross", "p_er1", "p_er2", "p_ret_abs"]
    sets = {
        "price+fund": FEATURES + FUND_ALL,
        "price+fund+path": FEATURES + FUND_ALL + PATH,
        "price+path": FEATURES + PATH,
    }
    print("\n=== SOL walk-forward (blind 2023-2026) ===")
    for label, feats in sets.items():
        dep_all = np.zeros(len(sol), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = sol[sol["year"] < ty]
            te = sol[sol["year"] == ty]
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
            dep_all[np.flatnonzero((sol["year"] == ty).to_numpy())[deploy]] = True
            precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(sol, dep_all)
        cum = period_cum(sol, dep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            m = (sol["year"] == ty).to_numpy() & dep
            r = np.where(m, sol["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  {label:17s}: cum={cum:+7.2f}% n={int(dep.sum()):3d} "
              f"P(calm|dep)={np.nanmean(precs)*100:4.0f}% "
              f"2023={by[0]:+6.1f}% 2024={by[1]:+6.1f}% "
              f"2025={by[2]:+6.1f}% 2026={by[3]:+6.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
