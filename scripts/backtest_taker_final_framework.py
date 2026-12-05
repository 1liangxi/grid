"""Test causal taker-imbalance features inside the settled final frameworks.

The goal is not to re-tune everything.  We keep the fixed early-stop rules and
compare:

  SOL: current ML calm entry            -> 12h / rng72*1.25 / ER>0.80 kill
       ML entry with taker features     -> same kill

  ETH: cross+stable + pos10<=0.90       -> 8h / rng72*1.25 / ER>0.75 kill
       plus causal taker entry filters  -> same kill

All features use only information available at the 3d session start.
"""

from __future__ import annotations

import os
import sys
import time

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
)
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
BASE_FEATURES = FEATURES + FUND_ALL


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> dict:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    years = {}
    for y in TEST_YEARS:
        idx = (df["year"] == y).to_numpy() & dep
        rr = rets[idx]
        years[y] = round(float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0, 2)
    return {
        "cum": cum,
        "false": false_cum,
        "n": int((dep & m).sum()),
        "years": years,
    }


def sol_ml_general(df: pd.DataFrame, feats: list[str]) -> np.ndarray:
    btc = load_cached("BTCUSDT")
    idx = set(df["start"]).intersection(btc["start"])
    df2 = df[df["start"].isin(idx)].reset_index(drop=True)
    b2 = btc[btc["start"].isin(idx)].reset_index(drop=True)
    df2["btc_rng72"] = b2["rng72"]
    df2["btc_er5"] = b2["er5"]
    df2["btc_fnd_last"] = b2["fnd_last"]
    df2["btc_fnd7"] = b2["fnd7_mean"]
    df2["btc_fnd30"] = b2["fnd30_mean"]
    dep_all = np.zeros(len(df2), dtype=bool)
    for ty in TEST_YEARS:
        tr = df2[df2["year"] < ty]
        te = df2[df2["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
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


def rolling_quantile_feature(df: pd.DataFrame, col: str) -> pd.Series:
    return df[col].rolling(52, min_periods=20).rank(pct=True).shift(1)


def eth_taker_filters(df: pd.DataFrame, cols: list[str]) -> list[tuple[str, np.ndarray]]:
    out = []
    for c in cols:
        q = rolling_quantile_feature(df, c)
        # Direction chosen from the sign of Spearman correlation with calm on the
        # training part only; this is a pre-registered simple filter, not a tuned
        # machine-learning model.
        train = df[df["year"] < 2023]
        finite = train[[c, "calm"]].dropna()
        if finite.empty or finite[c].nunique() < 5:
            continue
        corr = finite[c].corr(finite["calm"])
        out.append((c, q, 1.0 if corr >= 0 else -1.0))
    return out


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")

    # ---- SOL ----
    print("=== SOL current vs taker ML entry (same fixed kill) ===", flush=True)
    sol = prepare("SOLUSDT", btc)
    sol_taker = build_taker_features("SOLUSDT", sol)
    sol = pd.concat([sol, sol_taker], axis=1)
    taker_cols = list(sol_taker.columns)
    base_dep, sol_base = sol_ml_general(sol, BASE_FEATURES)
    full_dep, sol_full = sol_ml_general(sol, BASE_FEATURES + taker_cols)
    # Keep only the taker features that had meaningful single-feature calm AUC.
    selected = [
        "buy_share72",
        "net_delta72_share",
        "vol72_sum",
        "imb72_std",
        "ratio72_std",
        "vol24_sum",
        "imb24_std",
    ]
    sel_dep, sol_sel = sol_ml_general(sol, BASE_FEATURES + selected)
    for label, df, dep in (
        ("base", sol_base, base_dep),
        ("base+taker_all", sol_full, full_dep),
        ("base+taker_top", sol_sel, sel_dep),
    ):
        rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
        m = metrics(df, dep, rets)
        print(
            f"  {label:16s}: cum={m['cum']:+7.2f}% false={m['false']:+7.2f}% "
            f"n={m['n']} years={m['years']}",
            flush=True,
        )

    # ---- ETH ----
    print("\n=== ETH current cross entry vs taker filters (same fixed kill) ===", flush=True)
    eth = prepare("ETHUSDT", btc)
    eth_taker = build_taker_features("ETHUSDT", eth)
    eth = pd.concat([eth, eth_taker], axis=1)
    cur_dep, eth_df = eth_cross_deploy(eth)
    cur_dep = cur_dep & (eth_df["pos10"] <= 0.90).to_numpy()
    rets0 = early_returns_for_params(eth_df, cur_dep, "ETHUSDT", 8, 1.25, 0.75)
    m0 = metrics(eth_df, cur_dep, rets0)
    print(
        f"  {'current':16s}: cum={m0['cum']:+7.2f}% false={m0['false']:+7.2f}% "
        f"n={m0['n']} years={m0['years']}",
        flush=True,
    )

    # Single feature filters, one at a time.  Use four extreme quartiles to keep
    # it a simple causal gate rather than a continuous model.
    filter_cols = [
        "imb72_mean",
        "ratio72_mean",
        "vol24_z168",
        "ratio24_z168",
        "imb24_trend",
        "ratio24_trend",
        "buy_share72",
        "net_delta72_share",
    ]
    filters = eth_taker_filters(eth_df, filter_cols)
    for c, q, direction in filters:
        for lo, hi, tag in (
            (0.00, 0.25, "low25"),
            (0.75, 1.00, "high25"),
        ):
            if direction >= 0:
                keep = q >= lo if hi == 1.00 else q <= hi
            else:
                keep = q <= hi if lo == 0.00 else q >= lo
            dep = cur_dep & keep.to_numpy()
            if dep.sum() == 0:
                continue
            rets = early_returns_for_params(eth_df, dep, "ETHUSDT", 8, 1.25, 0.75)
            m = metrics(eth_df, dep, rets)
            print(
                f"  {c:16s} {tag:5s}: cum={m['cum']:+7.2f}% "
                f"false={m['false']:+7.2f}% n={m['n']} years={m['years']}",
                flush=True,
            )

    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
