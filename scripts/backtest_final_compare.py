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
"""Final compare: oracle (all true ranges) vs causal strategy, WITH stop-loss.

BTC weekly framework; SOL/ETH 3d framework (their settled scales).  True range
= ex-post amplitude <= median & ER <= median.  Both sides run the same grid
simulation incl. 6% disaster stop.  Reports returns / coverage / stop rates.

Usage:
  python scripts/backtest_final_compare.py
"""

from __future__ import annotations

import os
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
from backtest_calm_ml_funding import add_funding_features, build_dataset_cached, load_funding_series  # noqa: E402
from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    return add_funding_features(build_dataset_cached(sym), load_funding_series(sym))


def stats(df: pd.DataFrame, dep: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = np.where(m & dep, df["ret"].to_numpy(), 0.0)[m]
    cum = float((1 + r).prod() - 1) * 100
    by = {}
    for y in TEST_YEARS:
        mm = (df["year"] == y).to_numpy() & dep
        rr = np.where(mm, df["ret"].to_numpy(), 0.0)[mm]
        by[y] = round(float((1 + rr).prod() - 1) * 100, 2)
    depm = m & dep
    stop_rate = float(df.loc[depm, "stopped"].mean() * 100) if depm.sum() else 0.0
    print(f"  {label:10s}: blind={cum:+8.2f}% deployed={int(dep.sum()):3d} "
          f"stop_rate={stop_rate:4.1f}% years={by}")


def prec_recall(df: pd.DataFrame, dep: np.ndarray, true_mask: np.ndarray,
                label: str) -> None:
    """Precision/recall of a deployed mask vs ex-post true ranges."""
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    truem = m & true_mask
    hit = depm & truem
    n_dep = int(depm.sum())
    n_true = int(truem.sum())
    n_hit = int(hit.sum())
    n_total = int(m.sum())
    prec = n_hit / n_dep * 100 if n_dep else 0.0
    rec = n_hit / n_true * 100 if n_true else 0.0
    missed = n_true - n_hit
    print(f"  {label:10s}: total={n_total:4d}  deployed={n_dep:3d}  "
          f"true_in_deployed={n_hit:3d} ({prec:4.0f}%)  true_total={n_true:3d}  "
          f"coverage={rec:4.0f}%  missed={missed:3d}")


def sol_ml_deploy(df: pd.DataFrame) -> np.ndarray:
    btc = load_cached("BTCUSDT")
    idx = set(df["start"]).intersection(btc["start"])
    df2 = df[df["start"].isin(idx)].reset_index(drop=True)
    b2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
    df2["btc_rng72"] = b2["rng72"]
    df2["btc_er5"] = b2["er5"]
    df2["btc_fnd_last"] = b2["fnd_last"]
    df2["btc_fnd7"] = b2["fnd7_mean"]
    df2["btc_fnd30"] = b2["fnd30_mean"]
    feats = FEATURES + FUND_ALL
    dep_all = np.zeros(len(df2), dtype=bool)
    for ty in TEST_YEARS:
        tr = df2[df2["year"] < ty]
        te = df2[df2["year"] == ty]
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
        dep_all[np.flatnonzero((df2["year"] == ty).to_numpy())[p >= best_thr]] = True
    return overlay(df2, dep_all), df2


def eth_cross_deploy(df: pd.DataFrame) -> np.ndarray:
    from backtest_range_features import range_semantic_features, load_1h
    h = load_1h("ETHUSDT")
    sem = range_semantic_features(df, h)
    df2 = pd.concat([df.reset_index(drop=True), sem], axis=1)
    for c in ("n_cross", "ch_slope"):
        df2[f"{c}_q"] = df2[c].rolling(52, min_periods=20).rank(pct=True).shift(1)
    dep = ((df2["n_cross_q"] >= 0.6) & (df2["ch_slope_q"] <= 0.4)).to_numpy()
    return dep, df2


def main() -> None:
    t0 = time.time()
    # ---- BTC weekly ----
    print("=== BTC (weekly framework) ===")
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
    rows = []
    for ws in w["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            rows.append((np.nan, np.nan))
            continue
        o = sub["close"].iloc[0]
        rng = (sub["high"].max() - sub["low"].min()) / o
        lr_ = np.log(sub["close"] / sub["close"].shift(1)).dropna()
        er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        rows.append((rng, er))
    w["ar"], w["ae"] = zip(*rows)
    w = w.dropna(subset=["ar"])
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    pw = []
    for ws in w["week_start"]:
        lo_ = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo_) & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            pw.append(np.nan)
            continue
        lr_ = sub["lr"]
        pw.append(float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0)
    w["pw_er"] = pw
    true_rng = (w["ar"] <= w["ar"].median()) & (w["ae"] <= w["ae"].median())
    dep_o = wk_overlay(w, true_rng.to_numpy())
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep_c = wk_overlay(w, b0.to_numpy())
    stats(w, dep_o, "oracle")
    stats(w, dep_c, "causal B0")
    prec_recall(w, dep_c, true_rng.to_numpy(), "causal B0")
    print(f"  oracle weeks: {int(true_rng.sum())}, causal weeks: {int(dep_c.sum())} "
          f"({time.time()-t0:.0f}s)")

    # ---- SOL 3d ----
    print("\n=== SOL (3d framework) ===")
    sol = load_cached("SOLUSDT")
    dep_o = overlay(sol, (sol["calm"] == 1).to_numpy())
    dep_c, sol2 = sol_ml_deploy(sol)
    stats(sol2, dep_o, "oracle")
    stats(sol2, dep_c, "causal ML")
    prec_recall(sol2, dep_c, (sol2["calm"] == 1).to_numpy(), "causal ML")

    # ---- ETH 3d ----
    print("\n=== ETH (3d framework) ===")
    eth = load_cached("ETHUSDT")
    dep_o = overlay(eth, (eth["calm"] == 1).to_numpy())
    dep_c, eth2 = eth_cross_deploy(eth)
    stats(eth2, dep_o, "oracle")
    stats(eth2, dep_c, "cross+stable")
    prec_recall(eth2, dep_c, (eth2["calm"] == 1).to_numpy(), "cross+stable")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
