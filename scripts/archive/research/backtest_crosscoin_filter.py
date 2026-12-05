"""Cross-coin consensus filters on top of B0 (BTC weekly).

Audit showed true range weeks have low ETH/SOL prior-week ranges and low
volume, while polluted trend weeks have high cross-coin range/volume (BTC flat
but market still moving = rotation).  Test causal consensus filters using
rolling-median thresholds (adaptive, no fixed cutoffs).

Variants (pre-registered):
  B0                    settled baseline
  B0+ETH<med            + prior-week ETH range < rolling median
  B0+SOL<med            + prior-week SOL range < rolling median
  B0+ETH&SOL<med        + both
  B0+ETH&VOL<med        + ETH range & volume < medians
  B0+ETH&SOL&VOL<med    + all three

Walk-forward: select best on prior 3y, blind-test 2023-2026.

Usage:
  python scripts/backtest_crosscoin_filter.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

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


def weekly_range_volume(sym: str, ws_list: list, prior: bool) -> list:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    out = []
    for ws in ws_list:
        start = ws - timedelta(days=7) if prior else ws
        end = ws if prior else ws + timedelta(days=7)
        a = int(start.tz_convert("UTC").timestamp() * 1000)
        b = int(end.tz_convert("UTC").timestamp() * 1000)
        row = conn.execute(
            "SELECT MAX(high), MIN(low), AVG(volume) FROM candles "
            "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc>=? AND ts_utc<?",
            (sym, a, b)).fetchone()
        if not row or row[0] is None:
            out.append((np.nan, np.nan))
            continue
        # range relative to prior week close for stability
        cl = conn.execute(
            "SELECT close FROM candles WHERE market='perp' AND symbol=? AND timeframe='1m' "
            "AND ts_utc<? ORDER BY ts_utc DESC LIMIT 1", (sym, a)).fetchone()
        base = cl[0] if cl else 1.0
        rng = (row[0] - row[1]) / base
        out.append((float(rng), float(row[2]) if row[2] else np.nan))
    conn.close()
    return out


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
    print(f"weeks: {len(w)} ({time.time()-t0:.0f}s)", flush=True)

    ws_list = list(w["week_start"])
    eth_pr = weekly_range_volume("ETHUSDT", ws_list, prior=True)
    sol_pr = weekly_range_volume("SOLUSDT", ws_list, prior=True)
    btc_pr = weekly_range_volume("BTCUSDT", ws_list, prior=True)
    w["eth_pr_rng"] = [x[0] for x in eth_pr]
    w["sol_pr_rng"] = [x[0] for x in sol_pr]
    w["btc_pr_rng"] = [x[0] for x in btc_pr]
    w["btc_pr_vol"] = [x[1] for x in btc_pr]
    print(f"cross-coin features built ({time.time()-t0:.0f}s)", flush=True)

    # rolling medians (strictly causal: shift 1)
    for col in ("eth_pr_rng", "sol_pr_rng", "btc_pr_rng", "btc_pr_vol"):
        w[col + "_med"] = w[col].rolling(52, min_periods=20).median().shift(1)

    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    cands = {
        "B0": b0,
        "B0+ETH<med": b0 & (w["eth_pr_rng"] < w["eth_pr_rng_med"]),
        "B0+SOL<med": b0 & (w["sol_pr_rng"] < w["sol_pr_rng_med"]),
        "B0+ETH&SOL": b0 & (w["eth_pr_rng"] < w["eth_pr_rng_med"]) &
                      (w["sol_pr_rng"] < w["sol_pr_rng_med"]),
        "B0+ETH&VOL": b0 & (w["eth_pr_rng"] < w["eth_pr_rng_med"]) &
                      (w["btc_pr_vol"] < w["btc_pr_vol_med"]),
        "B0+ALL": b0 & (w["eth_pr_rng"] < w["eth_pr_rng_med"]) &
                  (w["sol_pr_rng"] < w["sol_pr_rng_med"]) &
                  (w["btc_pr_vol"] < w["btc_pr_vol_med"]),
    }
    # range-START capture: BTC prior trend + cross-coin calm + low volume
    band_w = (w["rng72"] >= 0.02) & (w["rng72"] <= 0.08)
    trend_end = w["pw_er"] >= 0.45
    eth_calm = w["eth_pr_rng"] < w["eth_pr_rng_med"]
    sol_calm = w["sol_pr_rng"] < w["sol_pr_rng_med"]
    vol_low = w["btc_pr_vol"] < w["btc_pr_vol_med"]
    cands["ENTRY_X"] = band_w & trend_end & eth_calm & vol_low
    cands["ENTRY_X2"] = band_w & trend_end & eth_calm & sol_calm & vol_low
    cands["B0|ENTRY_X"] = b0 | cands["ENTRY_X"]
    cands["B0|ENTRY_X2"] = b0 | cands["ENTRY_X2"]
    print("\n=== full-sample & blind per candidate ===")
    results = {}
    for name, raw in cands.items():
        dep = overlay(w, raw.to_numpy())
        cum = float((1 + w.loc[dep, "ret"]).prod() - 1) * 100
        blind = 1.0
        years = {}
        for y in TEST_YEARS:
            o = year_ret(w, dep, y)
            blind *= 1 + o / 100
            years[y] = round(o, 2)
        results[name] = (w, dep)
        print(f"  {name:12s}: full={cum:+7.2f}% blind={(blind-1)*100:+7.2f}% "
              f"deployed={int(dep.sum()):3d} years={years}")

    print("\n=== walk-forward (select best on prior 3y, blind) ===")
    oos = 1.0
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best, best_c = None, -10**9
        for name, (tbl, dep) in results.items():
            tm = np.isin(tbl["year"].to_numpy(), train)
            r = np.where(tm & dep, tbl["ret"].to_numpy(), 0.0)[tm]
            c = float((1 + r).prod() - 1) * 100
            if c > best_c:
                best_c, best = c, name
        tbl, dep = results[best]
        o = year_ret(tbl, dep, ty)
        oos *= 1 + o / 100
        print(f"  test {ty}: chose {best} (train {best_c:+.2f}%) -> blind {o:+.2f}%")
    print(f"\nwalk-forward compound: {(oos-1)*100:+.2f}%")


if __name__ == "__main__":
    main()
