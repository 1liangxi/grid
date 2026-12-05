"""Chain activity + early stop for SOL/ETH, compared against current entry masks."""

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

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    THRESHOLDS,
    add_funding_features,
    load_funding_series,
)
from backtest_chain_all_features_auc import activity_features  # noqa: E402
from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def ml_deploy(df: pd.DataFrame, feats: list[str]) -> np.ndarray:
    dep_all = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = make_model()
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = None, -10**9
        for thr in THRESHOLDS:
            p_tr = mdl.predict_proba(Xtr)[:, 1]
            d = overlay(tr, p_tr >= thr)
            c = period_cum(tr, d, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        dep_all[np.flatnonzero((df["year"] == ty).to_numpy())[p >= best_thr]] = True
    return overlay(df, dep_all)


def stats(df: pd.DataFrame, dep: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = df["ret"].to_numpy()[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    win = float((r > 0).mean() * 100) if len(r) else np.nan
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = df["ret"].to_numpy()[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    n_dep = int((dep & m).sum())
    prec = float(df.loc[dep & m, "calm"].mean() * 100) if n_dep else np.nan
    print(
        f"  {label:26s}: cum={cum:+8.2f}% win={win:4.0f}% "
        f"false_ret={false_cum:+8.2f}% prec={prec:3.0f}% n={n_dep}"
    )


def early_stop(df: pd.DataFrame, dep: np.ndarray, symbol: str) -> np.ndarray:
    df1m = load_1m(symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    dep_idx = df.index[dep & m]
    rets = df["ret"].to_numpy().copy()
    kills = 0
    for i in dep_idx:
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
        sub_until = sub[sub["ts_utc"] <= kt]
        if len(sub_until) < 60:
            continue
        rp = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub_until),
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
        rets[i] = res["net_pnl_pct"] / 100.0
        kills += 1
    return rets


def eval_early(df: pd.DataFrame, dep: np.ndarray, symbol: str, label: str) -> None:
    t0 = time.time()
    base_ret = df["ret"].to_numpy()
    early_ret = early_stop(df, dep, symbol)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r0 = base_ret[dep & m]
    r1 = early_ret[dep & m]
    c0 = float((1 + r0).prod() - 1) * 100 if len(r0) else 0.0
    c1 = float((1 + r1).prod() - 1) * 100 if len(r1) else 0.0
    print(
        f"  {label:26s}: full={c0:+8.2f}% early={c1:+8.2f}% "
        f"({time.time()-t0:.0f}s)"
    )


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        print(f"\n=== {sym} ===", flush=True)
        df = prepare(sym, btc)
        # Add chain activity columns.
        af = activity_features(sym, btc).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), af], axis=1)

        base_feats = FEATURES + FUND_ALL
        fee_feats = [c for c in af.columns if c.startswith("fee_")]
        all_feats = base_feats + list(af.columns)

        # Current baselines.
        if sym == "SOLUSDT":
            base_dep, _ = sol_ml_deploy(df)
        else:
            base_dep, _ = eth_cross_deploy(df)
        stats(df, base_dep, "current entry")
        stats(df, ml_deploy(df, base_feats + fee_feats), "ml + fees")
        stats(df, ml_deploy(df, all_feats), "ml + all activity")

        eval_early(df, base_dep, sym, "current + early stop")
        eval_early(df, ml_deploy(df, base_feats + fee_feats), sym, "fees + early stop")
        eval_early(df, ml_deploy(df, all_feats), sym, "all + early stop")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
