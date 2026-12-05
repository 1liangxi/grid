"""ML delayed-confirmation entry with walk-forward threshold selection."""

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
from backtest_early_stop_sol_eth import load_1m  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_intraday_partial_auc import partial_features_for_symbol  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
DELAYS = (6, 12, 24)
THRESHOLDS = (0.50, 0.55, 0.60, 0.65, 0.70)


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def grid_return_from(df1m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, rng72: float) -> float:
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


def precompute_new_window_rets(df: pd.DataFrame, symbol: str) -> dict[int, np.ndarray]:
    df1m = load_1m(symbol)
    out = {}
    for d in DELAYS:
        arr = np.full(len(df), np.nan)
        for i, r in df.iterrows():
            start = r["start"] + timedelta(hours=d)
            end = start + timedelta(days=3)
            v = grid_return_from(df1m, start, end, float(r["rng72"]))
            if np.isfinite(v):
                arr[i] = v
        out[d] = arr
        print(f"  precomputed delayed {d}h returns", flush=True)
    return out


def precompute_calm_probs(df: pd.DataFrame, partial: pd.DataFrame) -> dict[int, np.ndarray]:
    p = partial.merge(df[["start", "year"]], on=["start", "year"], how="left")
    out = {}
    years = sorted(df["year"].unique())
    for d in DELAYS:
        feats = [c for c in p.columns if c.startswith(f"p{d}_")]
        probs = np.full(len(df), np.nan)
        for ty in years:
            tr = p[(p["year"] < ty) & p[feats].notna().all(axis=1)]
            te_idx = np.flatnonzero((df["year"] == ty).to_numpy())
            if len(tr) < 20:
                continue
            keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
            med = tr[keep].median()
            Xtr = tr[keep].fillna(med)
            mdl = make_model()
            mdl.fit(Xtr, tr["calm"])
            for i in te_idx:
                row = p.iloc[i]
                if row[keep].isna().any():
                    continue
                Xte = pd.DataFrame([row[keep].fillna(med).to_numpy()], columns=keep)
                probs[i] = mdl.predict_proba(Xte)[0, 1]
        out[d] = probs
        print(f"  precomputed {d}h calm probs", flush=True)
    return out


def apply_entry(delay: int, threshold: float, probs: dict[int, np.ndarray], rets: dict[int, np.ndarray]) -> np.ndarray:
    p = probs[delay]
    r = rets[delay]
    return np.where(np.isfinite(p) & np.isfinite(r) & (p >= threshold), r, 0.0)


def compound(rets: np.ndarray, idx: np.ndarray) -> float:
    r = rets[idx]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def metrics(df: pd.DataFrame, rets: np.ndarray) -> tuple[float, int]:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    n = int((m & (rets != 0)).sum())
    return cum, n


def dep_metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> tuple[float, int]:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    n = int((dep & m).sum())
    return cum, n


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym, min_hours, rm, er in (
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ):
        print(f"\n=== {sym}: ML delayed entry ===", flush=True)
        df = prepare(sym, btc)
        partial = partial_features_for_symbol(sym, DELAYS)
        if sym == "SOLUSDT":
            cur_dep, _ = sol_ml_deploy(df)
        else:
            cur_dep, _ = eth_cross_deploy(df)
        base_early = early_returns_for_params(df, cur_dep, sym, min_hours, rm, er)
        bc, bn = dep_metrics(df, cur_dep, base_early)
        print(f"  current+fixed: cum={bc:+.2f}% n={bn}", flush=True)

        rets_map = precompute_new_window_rets(df, sym)
        probs = precompute_calm_probs(df, partial)
        yearly = {}
        for ty in TEST_YEARS:
            train_idx = np.flatnonzero((df["year"] < ty).to_numpy())
            best = None
            best_c = -10**9
            for d in DELAYS:
                for threshold in THRESHOLDS:
                    rets = apply_entry(d, threshold, probs, rets_map)
                    c = compound(rets, train_idx)
                    if c > best_c:
                        best_c = c
                        best = (d, threshold)
            test_idx = np.flatnonzero((df["year"] == ty).to_numpy())
            rets = apply_entry(best[0], best[1], probs, rets_map)
            yr = compound(rets, test_idx)
            n = int((test_idx & (rets[test_idx] != 0)).sum())
            yearly[ty] = (best, best_c, yr, n)
            print(f"  test {ty}: chose {best} (train={best_c:+.2f}%) -> {yr:+.2f}% n={n}")
        dyn_cum = 1.0
        for _, (_, _, yr, _) in yearly.items():
            dyn_cum *= 1 + yr / 100
        print(f"  ML delayed cumulative: {(dyn_cum-1)*100:+.2f}% vs fixed {bc:+.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
