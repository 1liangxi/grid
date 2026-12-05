"""Weekly detector + funding-rate filter (BTC).

The settled weekly strategy (B0 = rng72 in [0.03,0.06] and prior-week ER<0.45)
uses only price features.  We now add funding-rate conditions (strictly causal,
prior completed week) and walk-forward select among a small pre-registered set.

Usage:
  python scripts/backtest_weekly_funding.py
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
EIGHT_H = 28_800_000


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def load_funding_8h(symbol: str) -> pd.Series:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    rows = conn.execute(
        "SELECT funding_time, funding_rate FROM funding WHERE symbol=? ORDER BY funding_time",
        (symbol,),
    ).fetchall()
    conn.close()
    df = pd.DataFrame(rows, columns=["funding_time", "rate"])
    df["ts"] = pd.to_datetime(df["funding_time"] // EIGHT_H * EIGHT_H, unit="ms", utc=True)
    return df.drop_duplicates("ts", keep="last").set_index("ts")["rate"].sort_index()


def add_funding_features(weeks: pd.DataFrame, fund: pd.Series) -> pd.DataFrame:
    means, abss, stds, poss, ext = [], [], [], [], []
    for ws in weeks["week_start"]:
        ws_utc = ws.tz_convert("UTC")
        w = fund[(fund.index >= ws_utc - timedelta(days=7)) & (fund.index < ws_utc)]
        if len(w) < 5:
            means.append(np.nan); abss.append(np.nan); stds.append(np.nan)
            poss.append(np.nan); ext.append(np.nan)
            continue
        means.append(float(w.mean()))
        abss.append(float(w.abs().mean()))
        stds.append(float(w.std()))
        poss.append(float((w > 0).mean()))
        ext.append(float((w.abs() > 0.0005).mean()))
    weeks["fnd_w_mean"] = means
    weeks["fnd_w_abs"] = abss
    weeks["fnd_w_std"] = stds
    weeks["fnd_w_pos"] = poss
    weeks["fnd_w_ext"] = ext
    return weeks


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))

    print("building weekly table L10 ...", flush=True)
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
    print("adding funding features ...", flush=True)
    w = add_funding_features(w, load_funding_8h("BTCUSDT"))

    base = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    cands: dict[str, object] = {"C45": lambda ww: base}
    for t in (0.00010, 0.00015, 0.00020, 0.00030):
        cands[f"C45+fnd_abs<{t}"] = (
            lambda ww, t=t: base & (ww["fnd_w_abs"] < t))
    for t in (0.00005, 0.00010, 0.00020):
        cands[f"C45+fnd_std<{t}"] = (
            lambda ww, t=t: base & (ww["fnd_w_std"] < t))
    for t in (0.00010, 0.00020, 0.00030):
        cands[f"C45+|fnd_mean|<{t}"] = (
            lambda ww, t=t: base & (ww["fnd_w_mean"].abs() < t))

    print(f"\n=== walk-forward (train past 3y, blind test) n_cands={len(cands)} ===")
    wf = []
    oos = 1.0
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best, best_c = None, -10**9
        for name, fn in cands.items():
            dep = overlay(w, fn(w).to_numpy())
            tm = np.isin(w["year"].to_numpy(), train)
            r = np.where(tm & dep, w["ret"].to_numpy(), 0.0)[tm]
            c = float((1 + r).prod() - 1) * 100
            if c > best_c:
                best_c, best = c, name
        dep = overlay(w, cands[best](w).to_numpy())
        o = year_ret(w, dep, ty)
        oos *= 1 + o / 100
        wf.append({"test_year": ty, "chosen": best, "train_cum": round(best_c, 2),
                   "oos_cum": round(o, 2)})
        print(f"  test {ty}: chose {best} (train {best_c:+.2f}%) -> blind {o:+.2f}%",
              flush=True)
    print(f"\nwalk-forward compound 2023-2026: {(oos-1)*100:+.2f}%")

    # frozen C45 reference
    print("\n=== frozen references (L10, blind 2023-2026) ===")
    dep = overlay(w, cands["C45"](w).to_numpy())
    blind = 1.0
    for y in TEST_YEARS:
        blind *= 1 + year_ret(w, dep, y) / 100
    print(f"  C45: blind {(blind-1)*100:+.2f}%")
    # best single funding variant chosen on 2020-2022
    tr = np.isin(w["year"].to_numpy(), [2020, 2021, 2022])
    best_fixed, best_fc = None, -10**9
    for name, fn in cands.items():
        if name == "C45":
            continue
        dep = overlay(w, fn(w).to_numpy())
        r = np.where(tr & dep, w["ret"].to_numpy(), 0.0)[tr]
        c = float((1 + r).prod() - 1) * 100
        if c > best_fc:
            best_fixed, best_fc = name, c
    dep = overlay(w, cands[best_fixed](w).to_numpy())
    blind = 1.0
    for y in TEST_YEARS:
        blind *= 1 + year_ret(w, dep, y) / 100
    print(f"  {best_fixed} (chosen on 20-22, train {best_fc:+.2f}%): "
          f"blind {(blind-1)*100:+.2f}%")
    for y in TEST_YEARS:
        print(f"    {y}: {year_ret(w, dep, y):+.2f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
