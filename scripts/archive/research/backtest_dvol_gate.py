"""DVOL (30d implied vol index) as a range detector input (BTC weekly).

Theory: DVOL prices the market's EXPECTATION of future 30d volatility.  Low
DVOL -> market expects calm -> range more likely.  Unlike price features, this
is forward-looking information that is observable NOW.

Walk-forward: select best on prior 3y, blind-test 2023-2026.
Note: DVOL starts 2021-06, so 2020-2021H1 training rows have NaN (median fill).

Usage:
  python scripts/backtest_dvol_gate.py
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


def load_dvol(currency: str) -> pd.Series:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    rows = conn.execute(
        "SELECT ts_utc, close FROM dvol WHERE currency=? ORDER BY ts_utc", (currency,)).fetchall()
    conn.close()
    s = pd.Series([r[1] for r in rows],
                  index=pd.to_datetime([r[0] for r in rows], unit="ms", utc=True))
    return s.sort_index()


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

    dvol = load_dvol("BTC")
    w["dvol"] = [float(dvol.asof(ws.tz_convert("UTC") - timedelta(hours=1)))
                 if not np.isnan(dvol.asof(ws.tz_convert("UTC") - timedelta(hours=1))) else np.nan
                 for ws in w["week_start"]]
    w["dvol_med"] = w["dvol"].rolling(52, min_periods=15).median().shift(1)
    w["dvol_q30"] = w["dvol"].rolling(52, min_periods=15).quantile(0.30).shift(1)
    have = w["dvol"].notna()
    print(f"weeks with DVOL: {int(have.sum())} / {len(w)} "
          f"(range {w.loc[have,'dvol'].min():.1f}-{w.loc[have,'dvol'].max():.1f})", flush=True)

    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    cands = {
        "B0": b0,
        "B0+DVOL<med": b0 & (w["dvol"] < w["dvol_med"]),
        "B0+DVOL<q30": b0 & (w["dvol"] < w["dvol_q30"]),
        "B0+DVOL<45": b0 & (w["dvol"] < 45),
        "DVOL<med only": (w["dvol"] < w["dvol_med"]) & (w["pw_er"] < 0.45),
        "DVOL<q30 only": (w["dvol"] < w["dvol_q30"]) & (w["pw_er"] < 0.45),
    }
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
        print(f"  {name:15s}: full={cum:+7.2f}% blind={(blind-1)*100:+7.2f}% "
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
