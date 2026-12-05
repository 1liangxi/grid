"""BTC weekly ML: predict profitable/calm weeks with ML vs rule B0 (+39%)."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_detector_replacement_wf import overlay, year_ret  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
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
    print("loading BTC weekly table ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
    w["profit"] = (w["ret"] > 0).astype(int)
    print(f"weeks: {len(w)}, profit rate: {w['profit'].mean()*100:.0f}% "
          f"({time.time()-t0:.0f}s)")

    feats = ["rng72", "er24", "adx14", "er168", "pw_er"]
    print("\n=== BTC weekly ML (walk-forward blind 2023-2026) ===")
    for label in ("profit", "ret>0 only"):
        pass
    for target in ("profit",):
        dep_all = np.zeros(len(w), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr = w[w["year"] < ty]
            te = w[w["year"] == ty]
            keep = [c for c in feats if tr[c].nunique() > 1]
            Xtr = tr[keep].fillna(tr[keep].median())
            Xte = te[keep].fillna(tr[keep].median())
            mdl = HistGradientBoostingClassifier(
                max_iter=300, learning_rate=0.05, max_depth=3,
                min_samples_leaf=10, random_state=0)
            mdl.fit(Xtr, tr[target])
            best_thr, best_c = None, -10**9
            for thr in (0.5, 0.6, 0.7):
                p_tr = mdl.predict_proba(Xtr)[:, 1]
                d_ = overlay(tr, p_tr >= thr)
                tm = np.isin(tr["year"].to_numpy(), list(range(2020, ty)))
                r = np.where(tm & d_, tr["ret"].to_numpy(), 0.0)[tm]
                c = float((1 + r).prod() - 1) * 100
                if c > best_c:
                    best_thr, best_c = thr, c
            p = mdl.predict_proba(Xte)[:, 1]
            deploy = p >= best_thr
            dep_all[np.flatnonzero((w["year"] == ty).to_numpy())[deploy]] = True
            precs.append(float(te[target].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(w, dep_all)
        blind = 1.0
        by = {}
        for ty in TEST_YEARS:
            o = year_ret(w, dep, ty)
            blind *= 1 + o / 100
            by[ty] = round(o, 2)
        print(f"  ML target={target}: blind={(blind-1)*100:+7.2f}% n={int(dep.sum())} "
              f"prec={np.nanmean(precs)*100:.0f}% years={by}")

    # rule B0 reference
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep = overlay(w, b0.to_numpy())
    blind = 1.0
    by = {}
    for ty in TEST_YEARS:
        o = year_ret(w, dep, ty)
        blind *= 1 + o / 100
        by[ty] = round(o, 2)
    print(f"  rule B0       : blind={(blind-1)*100:+7.2f}% n={int(dep.sum())} years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
