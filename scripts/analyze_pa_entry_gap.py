"""Why does entry PA improve AUC but not strategy return?"""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    THRESHOLDS,
)
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_price_action_features_auc import entry_features  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def make_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )


def train_and_threshold(df: pd.DataFrame, feats: list[str], ty: int) -> tuple[np.ndarray, float, float]:
    tr = df[df["year"] < ty]
    te = df[df["year"] == ty]
    keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
    Xtr = tr[keep].fillna(tr[keep].median())
    Xte = te[keep].fillna(tr[keep].median())
    mdl = make_model()
    mdl.fit(Xtr, tr["calm"])
    best_thr, best_c = None, -10**9
    p_tr = mdl.predict_proba(Xtr)[:, 1]
    for thr in THRESHOLDS:
        d = overlay(tr, p_tr >= thr)
        c = period_cum(tr, d, list(range(2020, ty)))
        if c > best_c:
            best_thr, best_c = thr, c
    p_te = mdl.predict_proba(Xte)[:, 1]
    return p_te, best_thr, best_c


def summarize_year(df, dep, label, year):
    m = (df["year"] == year).to_numpy() & dep
    r = df.loc[m, "ret"].to_numpy()
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    calm = df.loc[m, "calm"].mean() * 100 if m.sum() else np.nan
    return len(r), cum, calm


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        print(f"\n=== {sym}: PA entry gap diagnosis ===", flush=True)
        df = prepare(sym, btc)
        pa = entry_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), pa], axis=1)
        base_feats = FEATURES + FUND_ALL
        pa_feats = base_feats + list(pa.columns)

        if sym == "SOLUSDT":
            current_dep, _ = sol_ml_deploy(df)
        else:
            current_dep, _ = eth_cross_deploy(df)

        base_dep = np.zeros(len(df), dtype=bool)
        pa_dep = np.zeros(len(df), dtype=bool)
        print("year  base_thr  pa_thr  base_n  pa_n  base_calm  pa_calm  base_ret  pa_ret")
        for ty in TEST_YEARS:
            p_base, thr_base, _ = train_and_threshold(df, base_feats, ty)
            p_pa, thr_pa, _ = train_and_threshold(df, pa_feats, ty)
            idx = np.flatnonzero((df["year"] == ty).to_numpy())
            bd = p_base >= thr_base
            pd_ = p_pa >= thr_pa
            base_dep[idx[bd]] = True
            pa_dep[idx[pd_]] = True
            bn, br, bc = summarize_year(df, base_dep, "base", ty)
            pn, pr, pc = summarize_year(df, pa_dep, "pa", ty)
            print(
                f"{ty}  {thr_base:.2f}  {thr_pa:.2f}  {bn:3d}  {pn:3d}  "
                f"{bc:4.0f}%  {pc:4.0f}%  {br:+7.2f}%  {pr:+7.2f}%"
            )

        # AUC by year for calm label.
        print("year  base_calm_auc  pa_calm_auc")
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            te = df[df["year"] == ty]
            keep_b = list(dict.fromkeys(c for c in base_feats if tr[c].nunique() > 1))
            keep_p = list(dict.fromkeys(c for c in pa_feats if tr[c].nunique() > 1))
            Xtrb = tr[keep_b].fillna(tr[keep_b].median())
            Xteb = te[keep_b].fillna(tr[keep_b].median())
            mdb = make_model(); mdb.fit(Xtrb, tr["calm"])
            pb = mdb.predict_proba(Xteb)[:, 1]
            Xtrp = tr[keep_p].fillna(tr[keep_p].median())
            Xtep = te[keep_p].fillna(tr[keep_p].median())
            mdp = make_model(); mdp.fit(Xtrp, tr["calm"])
            pp = mdp.predict_proba(Xtep)[:, 1]
            y = te["calm"].to_numpy()
            print(
                f"{ty}  {roc_auc_score(y,pb):.3f}  {roc_auc_score(y,pp):.3f}"
            )

        # Overlap between current and PA deployment.
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        overlap = int((current_dep & pa_dep & m).sum())
        print(
            f"current_n={(current_dep&m).sum()} pa_n={(pa_dep&m).sum()} "
            f"overlap={overlap}"
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
