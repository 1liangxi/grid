"""Weekly multi-coin test: does the settled BTC C45 signal generalise to ETH/SOL?

Builds weekly lockdown tables for ETH/SOL (same engine as BTC), applies the
settled BTC detector (rng72 in [0.03,0.06] + prior-week ER<0.45) computed on
BTC, and measures each coin's return on those deployment weeks.

Usage:
  python scripts/backtest_multicoin_weekly.py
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
from regime_research import build_features, load_1m  # noqa: E402

CAP = 10_000.0
TEST_YEARS = (2023, 2024, 2025, 2026)
START_2020 = 1_577_836_800_000  # 2020-01-01 UTC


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
    for sym, loader in (("BTCUSDT", load_btc_1m), ("ETHUSDT", lambda: load_1m("ETHUSDT", START_2020)),
                        ("SOLUSDT", lambda: load_1m("SOLUSDT", START_2020))):
        print(f"loading {sym} 1m ...", flush=True)
        df1m = loader()
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}
        ).dropna()
        f = build_features(h1)
        print(f"building weekly table {sym} L10 ...", flush=True)
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                            feature_shift_hours=1)
        d = df1m.set_index("ts_utc").resample("1D").last().dropna()
        d["lr"] = np.log(d["close"] / d["close"].shift(1))
        w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
        tables[sym] = w.set_index("week_start").sort_index()
        print(f"  {sym}: {len(w)} weeks ({time.time()-t0:.0f}s)", flush=True)

    btc = tables["BTCUSDT"]
    idx = btc.index.intersection(tables["ETHUSDT"].index).intersection(tables["SOLUSDT"].index)
    btc, eth, sol = btc.loc[idx], tables["ETHUSDT"].loc[idx], tables["SOLUSDT"].loc[idx]
    print(f"\naligned weeks: {len(idx)}")

    gate = (btc["rng72"] >= 0.03) & (btc["rng72"] <= 0.06) & (btc["pw_er"] < 0.45)
    dep = overlay(btc, gate.to_numpy())
    print("\n=== BTC C45 gate applied to each coin (blind 2023-2026) ===")
    for cname, coin in (("BTC", btc), ("ETH", eth), ("SOL", sol)):
        cum = year_ret(coin, dep, TEST_YEARS[0])
        blind = 1.0
        years = {}
        for y in TEST_YEARS:
            o = year_ret(coin, dep, y)
            blind *= 1 + o / 100
            years[y] = round(o, 2)
        print(f"  {cname}: blind {(blind-1)*100:+.2f}% years={years}")

    # combined: equal 1/3 split, all three deployed on the same gate
    pr = pd.Series(0.0, index=idx)
    for coin in (btc, eth, sol):
        r = np.where(dep, coin["ret"].to_numpy(), 0.0)
        pr += pd.Series(r, index=idx) / 3.0
    blind = 1.0
    years = {}
    for y in TEST_YEARS:
        m = pr.index.year == y
        rr = pr.to_numpy()[m]
        o = float((1 + rr).prod() - 1) * 100
        blind *= 1 + o / 100
        years[y] = round(o, 2)
    print(f"  COMBINED: blind {(blind-1)*100:+.2f}% years={years}")

    # deployment stats
    depw = btc.index[dep]
    print(f"\ndeployed weeks: {len(depw)} ({len(depw)/len(btc)*100:.0f}% of aligned)")
    print(f"avg ret per deployed week: BTC {btc.loc[depw,'ret'].mean()*100:+.2f}% "
          f"ETH {eth.loc[depw,'ret'].mean()*100:+.2f}% "
          f"SOL {sol.loc[depw,'ret'].mean()*100:+.2f}%")
    print(f"calm rate on deployed weeks: ETH {(eth.loc[depw,'ret']>0).mean()*100:.0f}% "
          f"SOL {(sol.loc[depw,'ret']>0).mean()*100:.0f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
