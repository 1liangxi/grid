"""Mid-week confirmation: catch the first week of a range without relaxing B0.

Baseline B0 judges once on Monday (rng72 in [3%,6%] & prior-week ER<0.45) and
therefore misses the first week of a range (prior week trending).  This script
adds a causal WEDNESDAY check on weeks B0 rejects: if Mon-Wed 48h is calm
(ER < thr, 48h range in [1%,8%]), deploy Wed 00:00 -> Mon 00:00.

Pre-registered confirmation thresholds {0.30, 0.40, 0.50}; no search.
Walk-forward same protocol (select best on prior 3y, blind 2023-2026).

Usage:
  python scripts/backtest_midweek_entry.py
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

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
DISASTER = 0.06
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def run_week(df1m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp,
             rp: float) -> dict:
    sub = df1m[(df1m["ts_cn"] >= start) & (df1m["ts_cn"] < end)]
    if len(sub) < 1000:
        return None
    res = run_neutral_lockdown(
        to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
        stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
        lock_levels=LOCK, disaster_buffer=DISASTER,
    )
    return {
        "ret": res["net_pnl_pct"] / 100.0,
        "week_close": float(sub["close"].iloc[-1]),
        "stopped": bool(res["stopped"]),
    }


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    print("building Monday-entry weekly table ...", flush=True)
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=NL, capital=CAP,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
    print(f"weeks: {len(w)} ({time.time()-t0:.0f}s)", flush=True)

    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    rejected = ~b0.to_numpy()
    b0_map = dict(zip(w["week_start"], b0.to_numpy()))
    print(f"B0 deploys {int(b0.sum())} weeks; {int(rejected.sum())} rejected weeks "
          f"eligible for mid-week check", flush=True)

    # causal Mon-Wed 48h confirmation features (strictly before Wed 00:00)
    h1_cn = h1.copy()
    h1_cn.index = h1_cn.index.tz_convert("Asia/Shanghai")
    h1_cn["lr"] = np.log(h1_cn["close"] / h1_cn["close"].shift(1))
    conf = {}
    for ws in w.loc[rejected, "week_start"]:
        mon = ws
        wed = ws + timedelta(days=2)
        sub = h1_cn[(h1_cn.index >= mon) & (h1_cn.index < wed)]
        if len(sub) < 20:
            conf[ws] = (np.nan, np.nan)
            continue
        lr_ = sub["lr"].dropna()
        er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        rng = (sub["high"].max() - sub["low"].min()) / sub["close"].iloc[0]
        conf[ws] = (er, rng)
    w["mon_wed_er"] = [conf.get(ws, (np.nan, np.nan))[0] for ws in w["week_start"]]
    w["mon_wed_rng"] = [conf.get(ws, (np.nan, np.nan))[1] for ws in w["week_start"]]

    # mid-week simulations for rejected weeks that pass the confirmation
    wed_starts = w.loc[rejected, "week_start"]
    mid_res = {}
    for ws in wed_starts:
        if np.isnan(w.loc[w["week_start"] == ws, "mon_wed_er"].iloc[0]):
            continue
        rp = float(np.clip(w.loc[w["week_start"] == ws, "rng72"].iloc[0], 0.02, 0.06))
        res = run_week(df1m, ws + timedelta(days=2), ws + timedelta(days=7), rp)
        if res:
            mid_res[ws] = res
    print(f"mid-week sims run: {len(mid_res)} ({time.time()-t0:.0f}s)", flush=True)

    def build_table(er_thr: float) -> pd.DataFrame:
        rows = []
        for _, r in w.iterrows():
            ws = r["week_start"]
            if b0_map[ws]:
                rows.append({"week_start": ws, "year": r["year"], "ret": r["ret"],
                             "week_close": r["week_close"], "stopped": r["stopped"],
                             "entry": "mon"})
            elif ws in mid_res and r["mon_wed_er"] < er_thr and \
                    0.01 <= r["mon_wed_rng"] <= 0.08:
                rows.append({"week_start": ws, "year": r["year"], "ret": mid_res[ws]["ret"],
                             "week_close": mid_res[ws]["week_close"],
                             "stopped": mid_res[ws]["stopped"], "entry": "wed"})
            else:
                rows.append({"week_start": ws, "year": r["year"], "ret": 0.0,
                             "week_close": r["week_close"], "stopped": False,
                             "entry": "none"})
        return pd.DataFrame(rows)

    from backtest_detector_replacement_wf import overlay, year_ret
    print("\n=== full-sample & blind ===")
    variants = {"B0": None}
    for thr in (0.30, 0.40, 0.50):
        variants[f"B0+MID{int(thr*100)}"] = thr
    results = {}
    for name, thr in variants.items():
        if thr is None:
            t = pd.DataFrame({
                "week_start": w["week_start"], "year": w["year"], "ret": w["ret"],
                "week_close": w["week_close"], "stopped": w["stopped"]})
            dep = overlay(t, b0.to_numpy())
        else:
            t = build_table(thr)
            dep = overlay(t, (t["entry"] != "none").to_numpy())
        cum = float((1 + t.loc[dep, "ret"]).prod() - 1) * 100
        blind = 1.0
        years = {}
        for y in TEST_YEARS:
            o = year_ret(t, dep, y)
            blind *= 1 + o / 100
            years[y] = round(o, 2)
        results[name] = (t, dep)
        n_wed = int((t["entry"] == "wed").sum()) if thr is not None else 0
        print(f"  {name:10s}: full={cum:+7.2f}% blind={(blind-1)*100:+7.2f}% "
              f"deployed={int(dep.sum()):3d} mid_wed={n_wed} years={years}")

    # walk-forward select
    print("\n=== walk-forward (select best on prior 3y, blind) ===")
    oos = 1.0
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best, best_c = None, -10**9
        for name, (t, dep) in results.items():
            tm = np.isin(t["year"].to_numpy(), train)
            r = np.where(tm & dep, t["ret"].to_numpy(), 0.0)[tm]
            c = float((1 + r).prod() - 1) * 100
            if c > best_c:
                best_c, best = c, name
        t, dep = results[best]
        o = year_ret(t, dep, ty)
        oos *= 1 + o / 100
        print(f"  test {ty}: chose {best} (train {best_c:+.2f}%) -> blind {o:+.2f}%")
    print(f"\nwalk-forward compound: {(oos-1)*100:+.2f}%")


if __name__ == "__main__":
    main()
