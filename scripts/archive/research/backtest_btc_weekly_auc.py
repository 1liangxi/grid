"""BTC weekly B0 identifiability and random-baseline audit.

Does NOT tune B0.  It measures:
  * out-of-sample AUC of the causal weekly features behind B0 vs the ex-post
    true-range oracle;
  * B0 cumulative return percentile against same-size random weekly samples.
"""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    print("building BTC weekly table ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]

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
    w = w.dropna(subset=["ar", "pw_er"]).reset_index(drop=True)

    true = (w["ar"] <= w["ar"].median()) & (w["ae"] <= w["ae"].median())
    b0_raw = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep_b0 = wk_overlay(w, b0_raw.to_numpy())
    blind = w["year"].isin(TEST_YEARS).to_numpy()
    rets = w["ret"].to_numpy()

    actual_cum = float((1 + rets[blind & dep_b0]).prod() - 1) * 100
    n_actual = int((blind & dep_b0).sum())
    print(f"B0 blind: {actual_cum:+.2f}% over {n_actual} weeks")

    # AUC of the causal B0 features using a simple logistic model.
    feats = ["rng72", "pw_er", "er24"]
    probs = np.full(len(w), np.nan)
    for ty in TEST_YEARS:
        tr = w[w["year"] < ty]
        te = w[w["year"] == ty]
        Xtr = tr[feats].fillna(tr[feats].median())
        Xte = te[feats].fillna(tr[feats].median())
        mdl = LogisticRegression(C=1.0, max_iter=1000, random_state=0)
        mdl.fit(Xtr, tr["ar"] <= tr["ar"].median())  # target is true-range only
        probs[np.flatnonzero((w["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]
    y = true.to_numpy()[blind]
    p = probs[blind]
    auc = roc_auc_score(y, p)
    print(f"OOS AUC of B0-style features vs true-range weeks: {auc:.3f}")

    # random baseline: same number of blind deployments, random weekly samples.
    blind_ret = rets[blind]
    rng = np.random.default_rng(0)
    sims = []
    n = max(n_actual, 1)
    for _ in range(5000):
        idx = rng.choice(len(blind_ret), size=n, replace=False)
        sims.append(float((1 + blind_ret[idx]).prod() - 1) * 100)
    sims = np.array(sims)
    pct = float((sims < actual_cum).mean() * 100)
    print(f"random baseline: mean={sims.mean():+.2f}% p5={np.percentile(sims,5):+.2f}% "
          f"p95={np.percentile(sims,95):+.2f}%")
    print(f"B0 actual percentile vs random: {pct:.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
