# --- LOAD-BEARING despite the name ------------------------------
# Imported at MODULE IMPORT TIME by `live_trading/signals.py`, `live_trading/sol_model.py`.
# Removing, renaming or moving this file breaks the live engine, not just
# a research script: the import sits at the top of the importing module,
# unconditionally, after `scripts/` is added to `sys.path`. The name says
# 'backtest' because that is how it started, not because that is all it is.
#
# Declared in `scripts/check_doc_truth.py` (LIVE_SURFACE_IMPORTS and
# DYNAMIC_REQUIREMENTS); a new cross-boundary import fails CI.
# --------------------------------------------------------------
"""ML calm classifier with funding-rate features (price-external info).

Recovered per-symbol datasets, when configured, are authoritative immutable
inputs and are identity-verified before use. Rebuildable datasets live only in
`output/dataset_cache` (or LIVE_TRADING_DATASET_CACHE) and may be regenerated.
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import build_dataset, overlay, period_cum, FEATURES  # noqa: E402
from tools.dataset_inputs import load_authoritative_recovered  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
CACHE = os.environ.get("LIVE_TRADING_DATASET_CACHE", os.path.join(ROOT, "output", "dataset_cache"))
os.makedirs(CACHE, exist_ok=True)

THRESHOLDS = (0.5, 0.6, 0.7)
TEST_YEARS = (2023, 2024, 2025, 2026)
EIGHT_H = 28_800_000

FUND_FEATURES = [
    "fnd_last", "fnd7_mean", "fnd30_mean", "fnd7_std", "fnd30_std",
    "fnd7_abs", "fnd30_abs", "fnd30_pos", "fnd_cum30",
]
FUND_EXTRA = [
    "fnd_extreme7", "fnd_peak_decay", "fnd_slope7", "fnd_neg7",
]


def build_dataset_cached(symbol: str) -> pd.DataFrame:
    recovered = load_authoritative_recovered(symbol)
    if recovered is not None:
        print(f"  loaded verified recovered {symbol} dataset", flush=True)
        return recovered

    path = os.path.join(CACHE, f"{symbol}.pkl")
    if os.path.exists(path):
        try:
            with open(path, "rb") as f:
                return pickle.load(f)
        except (NotImplementedError, ValueError, TypeError, AttributeError, EOFError, pickle.UnpicklingError):
            pass
    t0 = time.time()
    df = build_dataset(symbol)
    os.makedirs(CACHE, exist_ok=True)
    with open(path, "wb") as f:
        pickle.dump(df, f)
    print(f"  cached {symbol} rebuildable dataset ({time.time()-t0:.0f}s)", flush=True)
    return df


def load_funding_series(symbol: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT funding_time, funding_rate FROM funding WHERE symbol=? ORDER BY funding_time",
        (symbol,),
    ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = np.array([r[0] // EIGHT_H * EIGHT_H for r in rows])
    vals = np.array([r[1] for r in rows], dtype=float)
    s = pd.Series(vals, index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def add_funding_features(df: pd.DataFrame, fund: pd.Series) -> pd.DataFrame:
    if fund.empty:
        for c in FUND_FEATURES:
            df[c] = np.nan
        return df
    starts_ms = np.array([int(s.tz_convert("UTC").timestamp() * 1000) for s in df["start"]])
    pos = np.searchsorted(fund.index.to_numpy(), starts_ms, side="right") - 1
    pos = np.clip(pos, 0, len(fund) - 1)
    f7_mean = fund.rolling(21, min_periods=3).mean()
    f7_std = fund.rolling(21, min_periods=3).std()
    f7_abs = fund.abs().rolling(21, min_periods=3).mean()
    f30_mean = fund.rolling(90, min_periods=5).mean()
    f30_std = fund.rolling(90, min_periods=5).std()
    f30_abs = fund.abs().rolling(90, min_periods=5).mean()
    f30_pos = (fund > 0).astype(float).rolling(90, min_periods=5).mean()
    f30_cum = fund.rolling(90, min_periods=5).sum()
    f_extreme = (fund.abs() > 0.0005).astype(float).rolling(21, min_periods=3).mean()
    f_max90 = fund.rolling(90, min_periods=5).max()
    f_slope = fund.rolling(21, min_periods=3).mean().diff(21)
    f_neg = (fund < 0).astype(float).rolling(21, min_periods=3).mean()

    def at(arr: pd.Series) -> np.ndarray:
        v = arr.to_numpy()
        return np.where(pos >= 0, v[pos], np.nan)

    df["fnd_last"] = at(fund)
    df["fnd7_mean"] = at(f7_mean)
    df["fnd30_mean"] = at(f30_mean)
    df["fnd7_std"] = at(f7_std)
    df["fnd30_std"] = at(f30_std)
    df["fnd7_abs"] = at(f7_abs)
    df["fnd30_abs"] = at(f30_abs)
    df["fnd30_pos"] = at(f30_pos)
    df["fnd_cum30"] = at(f30_cum)
    df["fnd_extreme7"] = at(f_extreme)
    df["fnd_peak_decay"] = at(f_max90) - df["fnd_last"]
    df["fnd_slope7"] = at(f_slope)
    df["fnd_neg7"] = at(f_neg)
    return df


def walk_forward(df: pd.DataFrame, feats: list[str]) -> dict:
    results = {}
    for thr in THRESHOLDS:
        dep_all = np.zeros(len(df), dtype=bool)
        precisions = []
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            te = df[df["year"] == ty]
            Xtr = tr[feats].fillna(tr[feats].median())
            Xte = te[feats].fillna(tr[feats].median())
            mdl = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_depth=4, min_samples_leaf=20, random_state=0)
            mdl.fit(Xtr, tr["calm"])
            p = mdl.predict_proba(Xte)[:, 1]
            deploy = p >= thr
            idx = te.index[deploy]
            dep_all[idx] = True
            precisions.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
        dep = overlay(df, dep_all)
        results[thr] = {"cum": period_cum(df, dep, TEST_YEARS), "n": int(dep_all.sum()), "prec": round(float(np.nanmean(precisions)) * 100, 1) if precisions else None}
    sel_dep = np.zeros(len(df), dtype=bool)
    sel_prec = []
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        Xtr = tr[feats].fillna(tr[feats].median())
        mdl = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_depth=4, min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = None, -10**9
        for thr in THRESHOLDS:
            trp = mdl.predict_proba(Xtr)[:, 1]
            trdep = overlay(tr, trp >= thr)
            c = period_cum(tr, trdep, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        Xte = te[feats].fillna(tr[feats].median())
        p = mdl.predict_proba(Xte)[:, 1]
        deploy = p >= best_thr
        idx = te.index[deploy]
        sel_dep[idx] = True
        sel_prec.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
    dep = overlay(df, sel_dep)
    results["sel"] = {"cum": period_cum(df, dep, TEST_YEARS), "n": int(dep.sum()), "prec": round(float(np.nanmean(sel_prec)) * 100, 1) if sel_prec else None}
    return results


def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    datasets = {}
    for sym in symbols:
        print(f"building {sym} dataset ...", flush=True)
        datasets[sym] = build_dataset_cached(sym)
        print(f"  adding funding features to {sym} ...", flush=True)
        datasets[sym] = add_funding_features(datasets[sym], load_funding_series(sym))
    btc = datasets["BTCUSDT"]
    btc_map = {s: (r, e, fl, f7, f30) for s, r, e, fl, f7, f30 in zip(btc["start"], btc["rng72"], btc["er5"], btc["fnd_last"], btc["fnd7_mean"], btc["fnd30_mean"])}
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = datasets[sym]
        vals = [btc_map.get(s, (np.nan,) * 5) for s in df["start"]]
        df["btc_rng72"] = [v[0] for v in vals]
        df["btc_er5"] = [v[1] for v in vals]
        df["btc_fnd_last"] = [v[2] for v in vals]
        df["btc_fnd7"] = [v[3] for v in vals]
        df["btc_fnd30"] = [v[4] for v in vals]
    btc["btc_rng72"] = btc["rng72"]
    btc["btc_er5"] = btc["er5"]
    btc["btc_fnd_last"] = btc["fnd_last"]
    btc["btc_fnd7"] = btc["fnd7_mean"]
    btc["btc_fnd30"] = btc["fnd30_mean"]

    fund_all = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
    fund_all2 = FUND_FEATURES + FUND_EXTRA + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
    sets = {"A price only": FEATURES, "B price+funding": FEATURES + fund_all, "C funding only": fund_all, "B2 price+funding+extra": FEATURES + fund_all2}
    for sym in symbols:
        df = datasets[sym]
        print(f"\n=== {sym}: funding-feature experiment ===")
        for label, feats in sets.items():
            res = walk_forward(df, feats)
            r = res["sel"]
            print(f"  [{label}] train-sel: {r['cum']:+.2f}% ({r['n']} deploys, P(calm|deploy)={r['prec']}%) | thr0.5={res[0.5]['cum']:+.2f}% thr0.6={res[0.6]['cum']:+.2f}% thr0.7={res[0.7]['cum']:+.2f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
