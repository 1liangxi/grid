"""Check disaster-stop losses of settled strategies (leverage blowup risk)."""

from __future__ import annotations

import os
import pickle
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from backtest_range_features import range_semantic_features, load_1h  # noqa: E402
from regime_research import build_features  # noqa: E402


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def main() -> None:
    t0 = time.time()
    # BTC weekly B0 stops
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
    pw = []
    for ws in w["week_start"]:
        lo_ = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo_) & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            pw.append(np.nan)
            continue
        lr_ = sub["lr"]
        pw.append(float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0)
    w["pw_er"] = pw
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep = wk_overlay(w, b0.to_numpy())
    stopped = w.loc[dep & w["stopped"], "ret"]
    print(f"BTC B0: deployed {int(dep.sum())}, stopped {int((dep & w['stopped']).sum())}")
    if len(stopped):
        print(f"  stopped rets: {stopped.to_numpy()*100}")
        print(f"  worst stop: {stopped.min()*100:.2f}% notional -> "
              f"x5={stopped.min()*500:.0f}% x10={stopped.min()*1000:.0f}% balance")
    else:
        print("  no stops in blind period")

    # ETH cross+stable stops
    df = load_cached("ETHUSDT").sort_values("start").reset_index(drop=True)
    h = load_1h("ETHUSDT")
    sem = range_semantic_features(df, h)
    df = pd.concat([df, sem], axis=1)
    for c in ("n_cross", "ch_slope"):
        df[f"{c}_q"] = df[c].rolling(52, min_periods=20).rank(pct=True).shift(1)
    mask = ((df["n_cross_q"] >= 0.6) & (df["ch_slope_q"] <= 0.4)).to_numpy()
    stopped = df.loc[mask & df["stopped"], "ret"]
    print(f"\nETH cross+stable: deployed {int(mask.sum())}, stopped {int((mask & df['stopped']).sum())}")
    if len(stopped):
        print(f"  stopped rets: {stopped.to_numpy()*100}")
        print(f"  worst stop: {stopped.min()*100:.2f}% notional -> "
              f"x5={stopped.min()*500:.0f}% x10={stopped.min()*1000:.0f}% balance")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
