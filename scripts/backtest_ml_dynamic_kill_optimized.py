"""Optimized dynamic kill: choose horizon/threshold by training-period return."""

from __future__ import annotations

import os
import sys
import time
import warnings
from datetime import timedelta

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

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


def precompute_kill_returns(df: pd.DataFrame, symbol: str) -> dict[int, np.ndarray]:
    df1m = load_1m(symbol)
    out = {}
    for hh in HORIZONS:
        arr = np.full(len(df), np.nan)
        for i, r in df.iterrows():
            v = grid_return_for_slice(df1m, r["start"], r["start"] + timedelta(hours=hh), float(r["rng72"]))
            if np.isfinite(v):
                arr[i] = v
        out[hh] = arr
        print(f"  precomputed {hh}h kill returns", flush=True)
    return out


def precompute_probs(df: pd.DataFrame, partial: pd.DataFrame) -> dict[int, np.ndarray]:
    p = partial.merge(df[["start", "year", "ret"]], on=["start", "year"], how="left")
    out = {}
    years = sorted(df["year"].unique())
    for hh in HORIZONS:
        feats = [c for c in p.columns if c.startswith(f"p{hh}_")]
        probs = np.full(len(df), np.nan)
        for ty in years:
            tr = p[(p["year"] < ty) & p[feats].notna().all(axis=1)]
            te_idx = np.flatnonzero((df["year"] == ty).to_numpy())
            if len(tr) < 20:
                continue
            keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
            med = tr[keep].median()
            Xtr = tr[keep].fillna(med)
            ytr = (tr["ret"] > 0).astype(int)
            mdl = make_model()
            mdl.fit(Xtr, ytr)
            for i in te_idx:
                row = p.iloc[i]
                if row[keep].isna().any():
                    continue
                Xte = pd.DataFrame([row[keep].fillna(med).to_numpy()], columns=keep)
                probs[i] = mdl.predict_proba(Xte)[0, 1]
        out[hh] = probs
        print(f"  precomputed {hh}h probabilities", flush=True)
    return out


def apply_kill(
    schedule: tuple[int, ...],
    threshold: float,
    kill_rets: dict[int, np.ndarray],
    probs: dict[int, np.ndarray],
    full_rets: np.ndarray,
) -> np.ndarray:
    out = full_rets.copy()
    for i in range(len(full_rets)):
        for hh in schedule:
            p = probs[hh][i]
            kr = kill_rets[hh][i]
            if np.isfinite(p) and np.isfinite(kr) and p < threshold:
                out[i] = kr
                break
    return out


def compound(rets: np.ndarray, idx: np.ndarray) -> float:
    r = rets[idx]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    schedules = [(12,), (24,), (12, 24), (6, 12, 24)]
    thresholds = np.arange(0.35, 0.70, 0.05)

    for sym in ("SOLUSDT", "ETHUSDT"):
        print(f"\n=== {sym}: optimized dynamic kill ===", flush=True)
        df = prepare(sym, btc)
        partial = partial_features_for_symbol(sym, HORIZONS)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)

        full_rets = df["ret"].to_numpy()
        fixed = fixed_early_returns(df, dep, sym)
        kill_rets = precompute_kill_returns(df, sym)
        probs = precompute_probs(df, partial)

        m_test = np.isin(df["year"].to_numpy(), TEST_YEARS)
        test_idx = df.index[dep & m_test]
        print(
            f"  full={compound(full_rets, test_idx):+.2f}% "
            f"fixed={compound(fixed, test_idx):+.2f}%"
        )

        yearly = {}
        for ty in TEST_YEARS:
            train_idx = np.flatnonzero((df["year"] < ty).to_numpy())
            best = None
            best_c = -10**9
            for schedule in schedules:
                for threshold in thresholds:
                    rets = apply_kill(schedule, threshold, kill_rets, probs, full_rets)
                    c = compound(rets, train_idx)
                    if c > best_c:
                        best_c = c
                        best = (schedule, threshold)
            test_year_idx = np.flatnonzero((df["year"] == ty).to_numpy() & dep)
            rets = apply_kill(best[0], best[1], kill_rets, probs, full_rets)
            yr = compound(rets, test_year_idx)
            yearly[ty] = (best, best_c, yr)
            print(
                f"  test {ty}: chose {best} (train={best_c:+.2f}%) -> {yr:+.2f}%"
            )

        dyn_cum = 1.0
        for ty, (best, train_c, yr) in yearly.items():
            dyn_cum *= 1 + yr / 100
        print(
            f"  optimized dynamic cumulative: {(dyn_cum-1)*100:+.2f}% "
            f"(fixed cumulative: {compound(fixed, test_idx):+.2f}%)"
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
