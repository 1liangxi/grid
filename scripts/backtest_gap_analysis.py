"""Gap analysis: oracle (all true range weeks) vs causal B0 on BTC weekly.

Decomposes the oracle-vs-causal gap into:
  - coverage loss: true range weeks the causal detector missed
  - pollution cost: deployed weeks that were NOT true range weeks
  - execution loss: same-week return difference (should be ~0, table is fixed)

"True range week" is defined ex-post (weekly actual range & ER), strictly for
diagnosis -- not a deployable rule.

Usage:
  python scripts/backtest_gap_analysis.py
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

from backtest_detector_replacement_wf import overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m + weekly table ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
    print(f"weeks: {len(w)} ({time.time()-t0:.0f}s)", flush=True)

    # ex-post true-range definition from 1m within each week (diagnosis only)
    rows = []
    for ws in w["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            rows.append((np.nan, np.nan, np.nan))
            continue
        o = sub["close"].iloc[0]
        rng = (sub["high"].max() - sub["low"].min()) / o
        lr_ = np.log(sub["close"] / sub["close"].shift(1)).dropna()
        er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        rows.append((rng, er, float(sub["close"].iloc[-1] / o - 1)))
    w["actual_rng"], w["actual_er"], w["bh"] = zip(*rows)

    # oracle: true range weeks only (ex-post), same grid table
    for rng_lo, rng_hi, er_thr in ((0.02, 0.06, 0.45), (0.02, 0.06, 0.55),
                                   (0.02, 0.08, 0.50), (0.03, 0.08, 0.60)):
        true_rng = (w["actual_rng"] >= rng_lo) & (w["actual_rng"] <= rng_hi) & (w["actual_er"] < er_thr)
        oracle_cum = float((1 + w.loc[true_rng, "ret"]).prod() - 1) * 100
        n_oracle = int(true_rng.sum())

        # causal B0
        b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
        dep = overlay(w, b0.to_numpy())
        b0_cum = float((1 + w.loc[dep, "ret"]).prod() - 1) * 100

        # decomposition
        hit = dep & true_rng.to_numpy()
        miss = (~dep) & true_rng.to_numpy()
        poll = dep & (~true_rng.to_numpy())
        cov = hit.sum() / max(n_oracle, 1)
        prec = hit.sum() / max(dep.sum(), 1)
        print(f"\n=== oracle rng∈[{rng_lo},{rng_hi}] ER<{er_thr} ===")
        print(f"  oracle: {oracle_cum:+.2f}% over {n_oracle} true range weeks")
        print(f"  B0    : {b0_cum:+.2f}% over {int(dep.sum())} deployed weeks")
        print(f"  coverage (true weeks caught): {cov*100:.0f}%  "
              f"precision (deployed that were true): {prec*100:.0f}%")
        miss_cum = float((1 + w.loc[miss, "ret"]).prod() - 1) * 100 if miss.sum() else 0.0
        poll_cum = float((1 + w.loc[poll, "ret"]).prod() - 1) * 100 if poll.sum() else 0.0
        hit_cum = float((1 + w.loc[hit, "ret"]).prod() - 1) * 100 if hit.sum() else 0.0
        print(f"  caught true weeks: {hit_cum:+.2f}% ({int(hit.sum())}w) | "
              f"missed true weeks: {miss_cum:+.2f}% ({int(miss.sum())}w) | "
              f"polluted weeks: {poll_cum:+.2f}% ({int(poll.sum())}w)")

    # how many oracle weeks B0's rng72 band already sees (signal overlap)
    print("\n=== feature overlap: causal rng72 vs ex-post actual range ===")
    true_rng = (w["actual_rng"] >= 0.02) & (w["actual_rng"] <= 0.06) & (w["actual_er"] < 0.45)
    band = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06)
    print(f"  P(actual range 2-6% | causal rng72 in 3-6%): "
          f"{(w.loc[band, 'actual_rng'] >= 0.02).mean()*100:.0f}%")
    print(f"  correlation rng72 vs actual_rng: "
          f"{w[['rng72','actual_rng']].corr().iloc[0,1]:.3f}")


if __name__ == "__main__":
    main()
