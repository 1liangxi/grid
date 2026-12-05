"""TRX weekly B0 rule validation: is TRX the 'next BTC' (rule-friendly)?"""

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
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
TEST_YEARS = (2023, 2024, 2025, 2026)


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' "
        "AND ts_utc >= 1577836800000 ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert("Asia/Shanghai")
    return df.sort_values("ts_utc").reset_index(drop=True)


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    for sym in ("BNBUSDT", "BTCUSDT"):
        print(f"loading {sym} 1m ...", flush=True)
        df1m = load_1m(sym)
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        f = build_features(h1)
        d = df1m.set_index("ts_utc").resample("1D").last().dropna()
        d["lr"] = np.log(d["close"] / d["close"].shift(1))
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                            feature_shift_hours=1)
        w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
        print(f"  {sym}: {len(w)} weeks ({time.time()-t0:.0f}s)", flush=True)
        b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
        dep = overlay(w, b0.to_numpy())
        blind = 1.0
        by = {}
        for y in TEST_YEARS:
            o = year_ret(w, dep, y)
            blind *= 1 + o / 100
            by[y] = round(o, 2)
        full = float((1 + w.loc[dep, "ret"]).prod() - 1) * 100
        print(f"  B0: full={full:+7.2f}% blind={(blind-1)*100:+7.2f}% "
              f"deployed={int(dep.sum())} years={by}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
