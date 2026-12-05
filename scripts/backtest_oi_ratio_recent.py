"""OI + long/short feature screening for SOL and ETH.

Bybit provides 90d of OI / account long-short ratio, so this experiment is not
limited to a recent window anymore.  Two modes are supported:

  recent
    expanding one-step-ahead walk-forward over the most recent usable sessions;
  full (default)
    annual walk-forward, train on all sessions before test year, blind-test
    2023-2026, matching the price/funding studies.

The feature builder:

  1. builds causal 1h OI and account-ratio features from ``market='bybit'``;
  2. compares fixed feature sets under the same protocol.

This is intentionally a small-sample screening harness, not a final deployment
claim.  Use it to decide whether OI / long-short features deserve more data.

Usage:
  python scripts/backtest_oi_ratio_recent.py --mode full
  python scripts/backtest_oi_ratio_recent.py --mode recent
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
import argparse
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    THRESHOLDS,
    add_funding_features,
    load_funding_series,
)

DB = os.path.join(ROOT, "data", "market.db")
CACHE = os.path.join(ROOT, "output", "dataset_cache")

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]

OI_FEATURES = [
    "oi_level",
    "oi_chg_24h",
    "oi_chg_7d",
    "oi_rank_7d",
    "oi_z_7d",
]
LS_FEATURES = [
    "ls_level",
    "ls_chg_24h",
    "ls_chg_7d",
    "ls_rank_7d",
    "ls_z_7d",
    "buy_level",
    "buy_chg_24h",
    "buy_rank_7d",
]
BTC_FLOW_FEATURES = [
    "btc_oi_chg_24h",
    "btc_oi_rank_7d",
    "btc_ls_chg_24h",
    "btc_ls_rank_7d",
]

MIN_TRAIN = 8


def load_base(symbol: str) -> pd.DataFrame:
    with open(os.path.join(CACHE, f"{symbol}.pkl"), "rb") as f:
        return pickle.load(f)


def load_series(
    symbol: str,
    table: str,
    kind: str | None = None,
    timeframe: str = "1h",
) -> pd.Series:
    """Load a Bybit 1h series as a UTC-indexed pandas Series."""
    conn = sqlite3.connect(DB)
    if table == "open_interest":
        rows = conn.execute(
            "SELECT ts_utc, oi FROM open_interest "
            "WHERE market='bybit' AND symbol=? AND timeframe=? "
            "ORDER BY ts_utc",
            (symbol, timeframe),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT ts_utc, value FROM sentiment "
            "WHERE market='bybit' AND symbol=? AND kind=? AND timeframe=? "
            "ORDER BY ts_utc",
            (symbol, kind, timeframe),
        ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    vals = np.array([r[1] for r in rows], dtype=float)
    s = pd.Series(vals, index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def _asof_before(s: pd.Series, cutoff: pd.Timestamp, lag_hours: int) -> float:
    target = cutoff - timedelta(hours=lag_hours)
    sub = s[s.index <= target]
    return float(sub.iloc[-1]) if len(sub) else np.nan


def _flow_stats(s: pd.Series, cutoff: pd.Timestamp, label: str) -> dict:
    w = s[s.index < cutoff]
    out = {
        f"{label}_level": np.nan,
        f"{label}_chg_24h": np.nan,
        f"{label}_chg_7d": np.nan,
        f"{label}_rank_7d": np.nan,
        f"{label}_z_7d": np.nan,
    }
    if len(w) < 24:
        return out
    current = float(w.iloc[-1])
    out[f"{label}_level"] = current
    out[f"{label}_chg_24h"] = current - _asof_before(s, cutoff, 24)
    if len(w) >= 169:
        out[f"{label}_chg_7d"] = current - _asof_before(s, cutoff, 168)
    if len(w) >= 168:
        window = w.iloc[-168:]
        out[f"{label}_rank_7d"] = float((window.iloc[-1] > window).mean())
        std = float(window.std())
        if std and np.isfinite(std):
            out[f"{label}_z_7d"] = (current - float(window.mean())) / std
    return out


def build_flow_frame(symbol: str, starts: pd.Series) -> pd.DataFrame:
    """Return one row per 3d session with own-coin Bybit flow features."""
    oi = load_series(symbol, "open_interest")
    ls = load_series(symbol, "sentiment", "account_ls_ratio")
    buy = load_series(symbol, "sentiment", "account_buy_ratio")
    rows = []
    for start in starts:
        cutoff = start.tz_convert("UTC")
        row = {}
        row.update(_flow_stats(oi, cutoff, "oi"))
        row.update(_flow_stats(ls, cutoff, "ls"))
        row.update(_flow_stats(buy, cutoff, "buy"))
        row["start"] = start
        rows.append(row)
    return pd.DataFrame(rows)


def add_btc_cross(datasets: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    btc = datasets["BTCUSDT"]
    btc_map = {
        s: (r, e, fl, f7, f30)
        for s, r, e, fl, f7, f30 in zip(
            btc["start"],
            btc["rng72"],
            btc["er5"],
            btc["fnd_last"],
            btc["fnd7_mean"],
            btc["fnd30_mean"],
        )
    }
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
    return datasets


def make_model(n_train: int) -> HistGradientBoostingClassifier:
    leaf = max(2, min(20, max(1, n_train // 4)))
    return HistGradientBoostingClassifier(
        max_iter=200,
        learning_rate=0.05,
        max_depth=3,
        min_samples_leaf=leaf,
        random_state=0,
    )


def rolling_walk(df: pd.DataFrame, feats: list[str], threshold: str = "sel") -> dict:
    """Expanding one-step-ahead OOS eval over the recent-window rows."""
    dep_all = np.zeros(len(df), dtype=bool)
    precisions = []
    for i in range(MIN_TRAIN, len(df)):
        tr = df.iloc[:i]
        te = df.iloc[[i]]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        if not keep:
            continue
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = make_model(len(tr))
        mdl.fit(Xtr, tr["calm"])
        if threshold == "sel":
            best_thr, best_c = 0.5, -10**9
            for thr in THRESHOLDS:
                p_tr = mdl.predict_proba(Xtr)[:, 1]
                d = overlay(tr, p_tr >= thr)
                c = period_cum(tr, d, list(range(2020, 2027)))
                if c > best_c:
                    best_thr, best_c = thr, c
            thr = best_thr
        else:
            thr = float(threshold)
        p = mdl.predict_proba(Xte)[:, 1]
        deploy = p >= thr
        idx = te.index[deploy]
        dep_all[idx] = True
        if deploy.any():
            precisions.append(float(te.loc[idx, "calm"].mean()))
    deployed = dep_all.astype(bool)
    rets = df.loc[deployed, "ret"].to_numpy()
    cum = float((1 + rets).prod() - 1) * 100 if len(rets) else 0.0
    return {
        "cum": cum,
        "n": int(deployed.sum()),
        "prec": float(np.nanmean(precisions)) * 100 if precisions else np.nan,
    }


def annual_walk_forward(
    df: pd.DataFrame,
    feats: list[str],
    threshold: str = "sel",
    test_years: tuple[int, ...] = TEST_YEARS,
) -> dict:
    """Annual blind walk-forward, matching the existing price/funding protocol."""
    dep_all = np.zeros(len(df), dtype=bool)
    precisions = []
    for ty in test_years:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        if not keep:
            continue
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=20,
            random_state=0,
        )
        mdl.fit(Xtr, tr["calm"])
        if threshold == "sel":
            best_thr, best_c = 0.5, -10**9
            for thr in THRESHOLDS:
                p_tr = mdl.predict_proba(Xtr)[:, 1]
                d = overlay(tr, p_tr >= thr)
                c = period_cum(tr, d, list(range(2020, ty)))
                if c > best_c:
                    best_thr, best_c = thr, c
            thr = best_thr
        else:
            thr = float(threshold)
        p = mdl.predict_proba(Xte)[:, 1]
        deploy = p >= thr
        idx = te.index[deploy]
        dep_all[idx] = True
        if deploy.any():
            precisions.append(float(te.loc[idx, "calm"].mean()))
    dep = overlay(df, dep_all)
    by_year = {}
    for ty in test_years:
        m = (df["year"] == ty).to_numpy() & dep
        r = df.loc[m, "ret"].to_numpy()
        by_year[ty] = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    return {
        "cum": period_cum(df, dep, test_years),
        "cum_2024": period_cum(df, dep, (2024, 2025, 2026)),
        "n": int(dep.sum()),
        "prec": float(np.nanmean(precisions)) * 100 if precisions else np.nan,
        "by_year": by_year,
    }


def main() -> None:
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="full", choices=("full", "recent"))
    args = ap.parse_args()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    datasets = {}
    flow_frames = {}
    for sym in symbols:
        base = load_base(sym)
        datasets[sym] = add_funding_features(base, load_funding_series(sym))
        flow_frames[sym] = build_flow_frame(sym, base["start"])
    datasets = add_btc_cross(datasets)

    btc_flow = flow_frames["BTCUSDT"].rename(
        columns={
            "oi_chg_24h": "btc_oi_chg_24h",
            "oi_rank_7d": "btc_oi_rank_7d",
            "ls_chg_24h": "btc_ls_chg_24h",
            "ls_rank_7d": "btc_ls_rank_7d",
        }
    )
    btc_flow_cols = ["start"] + BTC_FLOW_FEATURES

    sets = {
        "A price only": FEATURES,
        "B price+fund": FEATURES + FUND_ALL,
        "C +OI": FEATURES + FUND_ALL + OI_FEATURES,
        "D +OI+LS": FEATURES + FUND_ALL + OI_FEATURES + LS_FEATURES,
        "E +OI+LS+BTC flow": FEATURES + FUND_ALL + OI_FEATURES + LS_FEATURES + BTC_FLOW_FEATURES,
    }

    for sym in ("SOLUSDT", "ETHUSDT"):
        df = datasets[sym].merge(flow_frames[sym], on="start", how="left")
        df = df.merge(btc_flow[btc_flow_cols], on="start", how="left")
        if args.mode == "recent":
            max_feats = FEATURES + FUND_ALL + OI_FEATURES + LS_FEATURES + BTC_FLOW_FEATURES
            usable = df[max_feats].notna().all(axis=1)
            recent = df[usable].sort_values("start").reset_index(drop=True)
            print(
                f"\n=== {sym} recent OI/LS screen === "
                f"(usable n={len(recent)}, min_train={MIN_TRAIN}, "
                f"test n={max(0, len(recent)-MIN_TRAIN)})",
                flush=True,
            )
            for label, feats in sets.items():
                sel = rolling_walk(recent, feats, "sel")
                fixed = rolling_walk(recent, feats, 0.5)
                print(
                    f"  {label:18s}: sel {sel['cum']:+7.2f}% n={sel['n']:2d} P={sel['prec']:4.0f}% | "
                    f"thr0.5 {fixed['cum']:+7.2f}% n={fixed['n']:2d} P={fixed['prec']:4.0f}%",
                    flush=True,
                )
        else:
            print(f"\n=== {sym} full 2023-2026 OI/LS screen ===", flush=True)
            for label, feats in sets.items():
                sel = annual_walk_forward(df, feats, "sel")
                fixed = annual_walk_forward(df, feats, 0.5)
                by = " ".join(
                    f"{ty}:{sel['by_year'].get(ty, 0.0):+6.1f}%" for ty in TEST_YEARS
                )
                print(
                    f"  {label:18s}: sel all {sel['cum']:+7.2f}% "
                    f"2024+ {sel['cum_2024']:+7.2f}% n={sel['n']:3d} P={sel['prec']:4.0f}% | "
                    f"thr0.5 {fixed['cum']:+7.2f}% 2024+ {fixed['cum_2024']:+7.2f}% "
                    f"n={fixed['n']:3d} P={fixed['prec']:4.0f}%",
                    flush=True,
                )
                print(f"    sel per-year: {by}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
