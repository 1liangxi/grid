"""Expected-payoff entry: P(calm)*avg_calm_ret + P(trend)*avg_trend_ret."""

from __future__ import annotations

import os
import sys
import time
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def metrics(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray) -> tuple[float, int]:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    return cum, int((dep & m).sum())


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym, min_hours, rm, er in (
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ):
        print(f"\n=== {sym}: expected-payoff entry ===", flush=True)
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            cur_dep, _ = sol_ml_deploy(df)
        else:
            cur_dep, _ = eth_cross_deploy(df)
        base_early = early_returns_for_params(df, cur_dep, sym, min_hours, rm, er)
        c0, n0 = metrics(df, cur_dep, base_early)
        print(f"  current+fixed: cum={c0:+.2f}% n={n0}", flush=True)

        feats = FEATURES + FUND_ALL
        exp_dep = np.zeros(len(df), dtype=bool)
        print("year  calm_mu  trend_mu  exp_thr  n  full  early")
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            te = df[df["year"] == ty]
            keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
            Xtr = tr[keep].fillna(tr[keep].median())
            Xte = te[keep].fillna(tr[keep].median())
            mdl = make_model()
            mdl.fit(Xtr, tr["calm"])
            p = mdl.predict_proba(Xte)[:, 1]
            mu1 = float(tr.loc[tr["calm"] == 1, "ret"].mean())
            mu0 = float(tr.loc[tr["calm"] == 0, "ret"].mean())
            expected = p * mu1 + (1 - p) * mu0
            # Fixed expectation gate, with a tiny positive margin.
            thr = 0.0
            dep = expected > thr
            idx = te.index.to_numpy()
            exp_dep[idx[dep]] = True
            full_r = df["ret"].to_numpy()
            early = early_returns_for_params(df, exp_dep, sym, min_hours, rm, er)
            n_dep = int(dep.sum())
            full_cum = float((1 + df.loc[idx[dep], "ret"]).prod() - 1) * 100 if n_dep else 0.0
            early_cum = float((1 + early[exp_dep & (df["year"] == ty).to_numpy()]).prod() - 1) * 100 if n_dep else 0.0
            print(
                f"{ty}  {mu1*100:+.2f}  {mu0*100:+.2f}  {thr:+.4f}  "
                f"{n_dep:3d}  {full_cum:+7.2f}%  {early_cum:+7.2f}%"
            )
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        r = df["ret"].to_numpy()[exp_dep & m]
        cum_full = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        early_all = early_returns_for_params(df, exp_dep, sym, min_hours, rm, er)
        r2 = early_all[exp_dep & m]
        cum_early = float((1 + r2).prod() - 1) * 100 if len(r2) else 0.0
        print(f"  expected payoff total: full={cum_full:+.2f}% early={cum_early:+.2f}% n={int((exp_dep&m).sum())}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
