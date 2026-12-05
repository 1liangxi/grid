"""Deep-dive on the SOL price+funding signal: per-year blind results,
feature importances, and leakage sanity checks."""

from __future__ import annotations

import os
import pickle
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES, TEST_YEARS, THRESHOLDS,
    add_funding_features, load_funding_series,
)

SYM = "SOLUSDT"
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def main() -> None:
    df = load_cached(SYM)
    btc = load_cached("BTCUSDT")
    btc_map = {s: (r, e, fl, f7, f30) for s, r, e, fl, f7, f30 in zip(
        btc["start"], btc["rng72"], btc["er5"],
        btc["fnd_last"], btc["fnd7_mean"], btc["fnd30_mean"])}
    vals = [btc_map.get(s, (np.nan,) * 5) for s in df["start"]]
    df["btc_rng72"] = [v[0] for v in vals]
    df["btc_er5"] = [v[1] for v in vals]
    df["btc_fnd_last"] = [v[2] for v in vals]
    df["btc_fnd7"] = [v[3] for v in vals]
    df["btc_fnd30"] = [v[4] for v in vals]
    feats = FEATURES + FUND_ALL

    print(f"=== {SYM} per-year blind results (price+funding) ===")
    yearly = {}
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = [c for c in feats if tr[c].nunique() > 1]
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
        deploy = p >= best_thr
        idx = te.index[deploy]
        rets = te.loc[idx, "ret"].to_numpy()
        calms = te.loc[idx, "calm"].to_numpy()
        n = int(deploy.sum())
        prec = float(calms.mean() * 100) if n else np.nan
        cum = float((1 + rets).prod() - 1) * 100 if n else 0.0
        avg = float(rets.mean() * 100) if n else np.nan
        yearly[ty] = (best_thr, n, prec, cum, avg)
        print(f"  {ty}: thr={best_thr} deploys={n} P(calm)={prec:.1f}% "
              f"cum={cum:+.2f}% avg/session={avg:+.2f}%", flush=True)
        # feature importance for this fold via permutation
        if ty == 2024:
            from sklearn.inspection import permutation_importance
            pi = permutation_importance(
                mdl, Xte, te["calm"].to_numpy(), n_repeats=20,
                random_state=0, scoring="accuracy", n_jobs=2)
            imp = sorted(zip(keep, pi.importances_mean), key=lambda x: -x[1])
            print("  top-12 importances (2024 fold, permutation):")
            for name, v in imp[:12]:
                print(f"    {name}: {v:.4f}")
    # overall
    total_n = sum(v[1] for v in yearly.values())
    print(f"\n  total deploys: {total_n}")

    # sanity: calm-session average return vs chosen sessions
    print("\n=== sanity: all sessions vs deployed ===")
    for ty in TEST_YEARS:
        te = df[df["year"] == ty]
        all_avg = float(te["ret"].mean() * 100)
        print(f"  {ty}: all-session avg={all_avg:+.3f}%  calm-rate={te['calm'].mean()*100:.0f}%")


if __name__ == "__main__":
    main()
