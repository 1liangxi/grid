"""Balance drawdown for SETTLED strategies under full-margin leverage."""

from __future__ import annotations

import os
import pickle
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
from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from backtest_range_features import range_semantic_features, load_1h  # noqa: E402
from regime_research import build_features  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def dd_series(rets: np.ndarray, lev: float) -> tuple[float, float]:
    eq = np.cumprod(1 + rets * lev)
    dd = float(((eq / np.maximum.accumulate(eq)) - 1).min() * 100)
    cum = float(np.prod(1 + rets * lev) - 1) * 100
    return cum, dd


def btc_weekly():
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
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
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep = wk_overlay(w, b0.to_numpy())
    m = np.isin(w["year"].to_numpy(), TEST_YEARS)
    return np.where(m & dep, w["ret"].to_numpy(), 0.0)[m]


def ml_rets(sym: str) -> np.ndarray:
    df = load_cached(sym)
    btc = load_cached("BTCUSDT")
    idx = set(df["start"]).intersection(btc["start"])
    df = df[df["start"].isin(idx)].reset_index(drop=True)
    b = btc[btc["start"].isin(idx)].reset_index(drop=True)
    df["btc_rng72"] = b["rng72"]
    df["btc_er5"] = b["er5"]
    df["btc_fnd_last"] = b["fnd_last"]
    df["btc_fnd7"] = b["fnd7_mean"]
    df["btc_fnd30"] = b["fnd30_mean"]
    feats = FEATURES + FUND_ALL
    dep = np.zeros(len(df), dtype=bool)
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
        pos = np.flatnonzero((df["year"] == ty).to_numpy())
        dep[pos[np.nan_to_num(np.nan)] if False else pos] = True  # placeholder
    return None


def eth_cross_rets() -> np.ndarray:
    df = load_cached("ETHUSDT").sort_values("start").reset_index(drop=True)
    h = load_1h("ETHUSDT")
    sem = range_semantic_features(df, h)
    df = pd.concat([df, sem], axis=1)
    for c in ("n_cross", "ch_slope"):
        df[f"{c}_q"] = df[c].rolling(52, min_periods=20).rank(pct=True).shift(1)
    mask = ((df["n_cross_q"] >= 0.6) & (df["ch_slope_q"] <= 0.4)).to_numpy()
    dep = overlay(df, mask)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    return np.where(m & dep, df["ret"].to_numpy(), 0.0)[m]


def main() -> None:
    t0 = time.time()
    print("=== settled strategies: balance drawdown under full-margin leverage ===")
    btc_r = btc_weekly()
    print(f"BTC B0 weeks={len(btc_r)}")
    for lev in (3, 5, 7, 10):
        cum, dd = dd_series(btc_r, lev)
        print(f"  BTC lev={lev}x: cum={cum:+.0f}% maxDD={dd:.0f}%")
    eth_r = eth_cross_rets()
    print(f"ETH cross+stable sessions={len(eth_r)}")
    for lev in (3, 5, 7, 10):
        cum, dd = dd_series(eth_r, lev)
        print(f"  ETH lev={lev}x: cum={cum:+.0f}% maxDD={dd:.0f}%")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
