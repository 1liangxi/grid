"""Quick price-structure screen for BNB/TRX weekly grids."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks, load_1m  # noqa: E402
from regime_research import build_features  # noqa: E402


def pw_er_for(weeks: pd.DataFrame, df1m: pd.DataFrame) -> pd.Series:
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    out = []
    for ws in weeks["week_start"]:
        lo = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            out.append(np.nan)
            continue
        lr = sub["lr"]
        out.append(float(abs(lr.sum()) / lr.abs().sum()) if lr.abs().sum() > 0 else 0.0)
    return pd.Series(out, index=weeks.index)


def metrics(w, dep):
    r = w["ret"].to_numpy()[dep]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    return cum, int(dep.sum())


def main() -> None:
    t0 = time.time()
    for sym in ("BNBUSDT", "TRXUSDT"):
        print(f"\n=== {sym} weekly screen ===", flush=True)
        df1m = load_1m(sym)
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}
        ).dropna()
        f = build_features(h1)
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000, feature_shift_hours=1)
        if w.empty:
            print("  no weeks")
            continue
        w["pw_er"] = pw_er_for(w, df1m)
        all_dep = np.ones(len(w), dtype=bool)
        cum, n = metrics(w, all_dep)
        print(f"  all weeks full grid: cum={cum:+.2f}% n={n}")
        # oracle calm by weekly realized range/ER below median
        ar = (w["week_close"] - w["week_close"].iloc[0])  # placeholder not used
        # use rng72 and er24 as features, not ex-post range; compute ex-post range quickly
        ranges, ers = [], []
        for _, row in w.iterrows():
            sub = df1m[
                (df1m["ts_cn"] >= row["week_start"])
                & (df1m["ts_cn"] < row["week_start"] + timedelta(days=7))
            ]
            if len(sub) < 1000:
                ranges.append(np.nan)
                ers.append(np.nan)
                continue
            o = sub["close"].iloc[0]
            rng = (sub["high"].max() - sub["low"].min()) / o
            lr = np.log(sub["close"] / sub["close"].shift(1)).dropna()
            er = abs(lr.sum()) / lr.abs().sum() if lr.abs().sum() > 0 else 0.0
            ranges.append(rng)
            ers.append(er)
        w["ar"] = ranges
        w["ae"] = ers
        true_calm = (w["ar"] <= w["ar"].median()) & (w["ae"] <= w["ae"].median())
        dep_o = wk_overlay(w, true_calm.to_numpy())
        cum_o, n_o = metrics(w, dep_o)
        print(f"  oracle calm: cum={cum_o:+.2f}% n={n_o}")
        # B0-like price rule
        b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
        dep_b0 = wk_overlay(w, b0.to_numpy())
        cum_b0, n_b0 = metrics(w, dep_b0)
        print(f"  B0-like price rule: cum={cum_b0:+.2f}% n={n_b0}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
