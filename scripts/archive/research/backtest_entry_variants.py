"""Range-ENTRY detection: catch the first week of a range (post-trend calm).

The settled B0 requires prior-72h volatility in [3%,6%] AND prior-week ER<0.45
-- a confirmation gate that inherently misses the first week of a range, which
the gap analysis showed is the most profitable (avg +1.0~1.1%/week vs +0.6%).

Pre-registered causal variants (no threshold search):
  C45   : rng72 in [0.03,0.06] & pw_er<0.45                 (settled baseline)
  WIDE  : rng72 in [0.02,0.08] & pw_er<0.50                 (wider vol band)
  ENTRY : rng72 in [0.02,0.08] (no ER gate)                  (post-trend entry)
  ENTRY2: rng72 in [0.02,0.08] & (pw_er<0.50 or er24<0.30)   (trend just ended)
  UNION : C45 | ENTRY

Walk-forward: select best on prior 3 years, blind-test 2023-2026 (same protocol
as backtest_detector_replacement_wf).

Usage:
  python scripts/backtest_entry_variants.py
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
    print("loading BTC 1m + weekly table ...", flush=True)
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

    band_w = (w["rng72"] >= 0.02) & (w["rng72"] <= 0.08)
    cands = {
        "C45": (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45),
        "WIDE": band_w & (w["pw_er"] < 0.50),
        "ENTRY": band_w,
        "ENTRY2": band_w & ((w["pw_er"] < 0.50) | (w["er24"] < 0.30)),
        "UNION": ((w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)) | band_w,
    }
    print("\n=== full-sample & blind per candidate ===")
    for name, raw in cands.items():
        dep = overlay(w, raw.to_numpy())
        cum = float((1 + w.loc[dep, "ret"]).prod() - 1) * 100
        blind = 1.0
        years = {}
        for y in TEST_YEARS:
            o = year_ret(w, dep, y)
            blind *= 1 + o / 100
            years[y] = round(o, 2)
        print(f"  {name:6s}: full={cum:+7.2f}% blind={(blind-1)*100:+7.2f}% "
              f"deployed={int(dep.sum()):3d} years={years}")

    print("\n=== walk-forward (select best on prior 3y, blind) ===")
    oos = 1.0
    wf = []
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best, best_c = None, -10**9
        for name, raw in cands.items():
            dep = overlay(w, raw.to_numpy())
            tm = np.isin(w["year"].to_numpy(), train)
            r = np.where(tm & dep, w["ret"].to_numpy(), 0.0)[tm]
            c = float((1 + r).prod() - 1) * 100
            if c > best_c:
                best_c, best = c, name
        dep = overlay(w, cands[best].to_numpy())
        o = year_ret(w, dep, ty)
        oos *= 1 + o / 100
        wf.append((ty, best, round(best_c, 2), round(o, 2)))
        print(f"  test {ty}: chose {best} (train {best_c:+.2f}%) -> blind {o:+.2f}%")
    print(f"\nwalk-forward compound: {(oos-1)*100:+.2f}%")


if __name__ == "__main__":
    main()
