"""Learned dynamic kill model vs current fixed early-stop rule.

For each current-entry session, inspect partial-path features at 6h/12h/24h.
If a walk-forward profit classifier says the session is unlikely to end
profitably, kill it at that checkpoint.  Compare against full session and the
existing 12h/rng1.5/ER0.80 fixed kill rule.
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

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml_funding import (  # noqa: E402
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_intraday_partial_auc import partial_features_for_symbol  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
HORIZONS = (6, 12, 24)


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def grid_return_for_slice(df1m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, rng72: float) -> float:
    sub = df1m[(df1m["ts_cn"] >= start) & (df1m["ts_cn"] < end)]
    if len(sub) < 60:
        return np.nan
    rp = float(np.clip(rng72, 0.02, 0.06))
    res = run_neutral_lockdown(
        to_arrays(sub),
        CAP,
        NL,
        rp,
        MAKER_FEE,
        TAKER_FEE,
        FUNDING,
        stop_buffer=0.0,
        skip_band=0.25,
        funding_mode="both_pay",
        lock_levels=6,
        disaster_buffer=0.06,
    )
    return res["net_pnl_pct"] / 100.0


def fixed_early_returns(df: pd.DataFrame, dep: np.ndarray, symbol: str) -> np.ndarray:
    df1m = load_1m(symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    rets = df["ret"].to_numpy().copy()
    for i in df.index[dep & m]:
        r = df.loc[i]
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
        kt = kill_time(sub, float(r["rng72"]), 12, 1.5, 0.80)
        if kt is None:
            continue
        v = grid_return_for_slice(df1m, r["start"], kt.tz_convert("Asia/Shanghai"), float(r["rng72"]))
        if np.isfinite(v):
            rets[i] = v
    return rets


def dynamic_returns(
    df: pd.DataFrame,
    partial: pd.DataFrame,
    dep: np.ndarray,
    symbol: str,
    threshold: float = 0.50,
) -> np.ndarray:
    df1m = load_1m(symbol)
    p = partial.merge(df[["start", "year", "ret", "rng72", "calm"]], on=["start", "year"], how="left")
    rets = df["ret"].to_numpy().copy()
    probs = {hh: np.full(len(df), np.nan) for hh in HORIZONS}

    # Walk-forward fit per horizon on all sessions with partial features.
    for hh in HORIZONS:
        feats = [c for c in p.columns if c.startswith(f"p{hh}_")]
        for ty in TEST_YEARS:
            tr = p[(p["year"] < ty) & p[feats].notna().all(axis=1)]
            te_idx = np.flatnonzero((df["year"] == ty).to_numpy())
            if len(tr) < 20:
                continue
            keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
            med = tr[keep].median()
            Xtr = tr[keep].fillna(med)
            mdl = make_model()
            mdl.fit(Xtr, (tr["ret"] > 0).astype(int))
            for i in te_idx:
                row = p.iloc[i]
                if row[keep].isna().any():
                    continue
                Xte = pd.DataFrame([row[keep].fillna(med)], columns=keep)
                probs[hh][i] = mdl.predict_proba(Xte)[0, 1]

    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    kills = 0
    for i in df.index[dep & m]:
        r = df.loc[i]
        for hh in HORIZONS:
            prob = probs[hh][i]
            if np.isfinite(prob) and prob < threshold:
                end = r["start"] + timedelta(hours=hh)
                v = grid_return_for_slice(df1m, r["start"], end, float(r["rng72"]))
                if np.isfinite(v):
                    rets[i] = v
                    kills += 1
                break
    return rets


def summarize(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    win = float((r > 0).mean() * 100) if len(r) else np.nan
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    print(
        f"  {label:26s}: cum={cum:+8.2f}% win={win:4.0f}% "
        f"false_ret={false_cum:+8.2f}% n={int((dep&m).sum())}"
    )


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        print(f"\n=== {sym} ===", flush=True)
        df = prepare(sym, btc)
        partial = partial_features_for_symbol(sym, HORIZONS)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)

        summarize(df, dep, df["ret"].to_numpy(), "current entry full")
        fixed = fixed_early_returns(df, dep, sym)
        summarize(df, dep, fixed, "current + fixed early")
        dyn = dynamic_returns(df, partial, dep, sym, threshold=0.50)
        summarize(df, dep, dyn, "current + ML dynamic kill")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
