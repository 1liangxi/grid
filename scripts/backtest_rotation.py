"""Three-coin rotation: deploy on whichever coin(s) pass their weekly detector.

All coins use the SAME pre-registered detector (rng72 in [3%,6%] + prior-week
ER<0.45) -- deliberately not per-coin tuned, to avoid overfitting.  Strategy:
  S1: single capital, deploy on the one strongest signal coin each week
  S2: split capital equally across all coins that pass
  S3: BTC priority, leftover to others
Compare vs BTC-only (B0) and measure overlap / utilisation.

Usage:
  python scripts/backtest_rotation.py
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
from regime_research import build_features, load_1m  # noqa: E402

CAP = 10_000.0
TEST_YEARS = (2023, 2024, 2025, 2026)
START_2020 = 1_577_836_800_000


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    tables = {}
    for sym, loader in (("BTCUSDT", load_btc_1m),
                        ("ETHUSDT", lambda: load_1m("ETHUSDT", START_2020)),
                        ("SOLUSDT", lambda: load_1m("SOLUSDT", START_2020))):
        print(f"loading {sym} ...", flush=True)
        df1m = loader()
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        f = build_features(h1)
        d = df1m.set_index("ts_utc").resample("1D").last().dropna()
        d["lr"] = np.log(d["close"] / d["close"].shift(1))
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                            feature_shift_hours=1)
        w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
        w["ret"] = w["ret"].fillna(0.0)
        tables[sym] = w.set_index("week_start").sort_index()
        print(f"  {sym}: {len(w)} weeks ({time.time()-t0:.0f}s)", flush=True)

    idx = tables["BTCUSDT"].index.intersection(tables["ETHUSDT"].index).intersection(
        tables["SOLUSDT"].index)
    tbl = {s: tables[s].loc[idx] for s in tables}
    print(f"\naligned weeks: {len(idx)}")

    # adaptive-percentile detector (per-coin rolling, causal) vs fixed B0
    sig = {}
    sig_adapt = {}
    for sym, tb in tbl.items():
        rng_lo = tb["rng72"].rolling(52, min_periods=20).quantile(0.35).shift(1)
        rng_hi = tb["rng72"].rolling(52, min_periods=20).quantile(0.70).shift(1)
        d = (tb["rng72"] >= 0.03) & (tb["rng72"] <= 0.06) & (tb["pw_er"] < 0.45)
        da = (tb["rng72"] >= rng_lo) & (tb["rng72"] <= rng_hi) & (tb["pw_er"] < 0.45)
        sig[sym] = d.to_numpy()
        sig_adapt[sym] = da.to_numpy()
        dep = overlay(tb, d.to_numpy())
        blind = 1.0
        for y in TEST_YEARS:
            m = (tb["year"] == y).to_numpy() & dep
            r = np.where(m, tb["ret"].to_numpy(), 0.0)[m]
            blind *= 1 + float((1 + r).prod() - 1)
        depa = overlay(tb, da.to_numpy())
        blinda = 1.0
        for y in TEST_YEARS:
            m = (tb["year"] == y).to_numpy() & depa
            r = np.where(m, tb["ret"].to_numpy(), 0.0)[m]
            blinda *= 1 + float((1 + r).prod() - 1)
        print(f"  {sym}: fixedB0 deployed={int(dep.sum()):3d} blind={(blind-1)*100:+7.2f}% | "
              f"adapt deployed={int(depa.sum()):3d} blind={(blinda-1)*100:+7.2f}%")

    sigm = np.vstack([sig_adapt["BTCUSDT"], sig_adapt["ETHUSDT"], sig_adapt["SOLUSDT"]]).T
    n_any = int((sigm.sum(axis=1) > 0).sum())
    print(f"\nadaptive overlap: any={n_any} ({n_any/len(idx)*100:.0f}%)")

    rets = np.vstack([tbl["BTCUSDT"]["ret"].to_numpy(),
                      tbl["ETHUSDT"]["ret"].to_numpy(),
                      tbl["SOLUSDT"]["ret"].to_numpy()]).T
    years = tbl["BTCUSDT"]["year"].to_numpy()

    def cum_of(r: np.ndarray) -> float:
        return float((1 + r).prod() - 1) * 100

    def blind_of(r: np.ndarray) -> tuple[float, dict]:
        b = 1.0
        by = {}
        for y in TEST_YEARS:
            m = years == y
            rr = r[m]
            o = float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0
            b *= 1 + o / 100
            by[y] = round(o, 2)
        return (b - 1) * 100, by

    print("\n=== rotation strategies with ADAPTIVE per-coin detectors ===")
    r_s1 = np.zeros(len(idx))
    r_s2 = np.zeros(len(idx))
    r_s3 = np.zeros(len(idx))
    used = np.zeros(len(idx))
    for i in range(len(idx)):
        passers = np.flatnonzero(sigm[i])
        if len(passers) == 0:
            continue
        used[i] = 1
        # S1: pick the lowest rng72 (calmest)
        best = min(passers, key=lambda c: tbl[list(tbl)[c]]["rng72"].iloc[i])
        r_s1[i] = rets[i, best]
        # S2: equal split across all passers
        r_s2[i] = rets[i, passers].mean()
        # S3: BTC first, then equal split of remainder
        if sigm[i, 0]:
            rem = rets[i, 1:][sigm[i, 1:]]
            r_s3[i] = 0.5 * rets[i, 0] + (0.5 * rem.mean() if len(rem) else 0.0)
        else:
            rem = rets[i, 1:][sigm[i, 1:]]
            r_s3[i] = rem.mean() if len(rem) else 0.0

    b0_r = np.where(np.vstack([sig["BTCUSDT"], sig["ETHUSDT"], sig["SOLUSDT"]]).T[:, 0],
                    rets[:, 0], 0.0)
    for label, r in (("BTC only (B0)", b0_r), ("S1 calmest", r_s1),
                     ("S2 equal split", r_s2), ("S3 BTC priority", r_s3)):
        full = cum_of(r)
        blind, by = blind_of(r)
        n = int((r != 0).sum())
        print(f"  {label:16s}: full={full:+7.2f}% blind={blind:+7.2f}% "
              f"active_weeks={n:3d} years={by}")
    print(f"  utilisation (any deployment): {n_any}/{len(idx)} = {n_any/len(idx)*100:.0f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
