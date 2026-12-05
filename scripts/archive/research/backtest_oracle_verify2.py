"""Second-pass oracle verification: blind period (2023-2026) and weekly bands."""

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

from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def compound(r) -> float:
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    # 3d calm on blind period only
    print("=== 3-day calm on blind 2023-2026 only ===")
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym)
        b = df[df["year"].isin(TEST_YEARS)]
        rq, eq = b["sess_rng"].median(), b["sess_er"].median()
        calm = (b["sess_rng"] <= rq) & (b["sess_er"] <= eq)
        print(f"  {sym}: calm n={int(calm.sum())}/{len(b)} "
              f"cum={compound(b.loc[calm,'ret']):+9.2f}% "
              f"avg={b.loc[calm,'ret'].mean()*100:+.3f}%")

    # weekly oracle on BTC
    print("\n=== BTC weekly oracle (ex-post actual range bands) ===")
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
    rows = []
    for ws in w["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            rows.append((np.nan, np.nan))
            continue
        o = sub["close"].iloc[0]
        rng = (sub["high"].max() - sub["low"].min()) / o
        lr_ = np.log(sub["close"] / sub["close"].shift(1)).dropna()
        er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        rows.append((rng, er))
    w["actual_rng"], w["actual_er"] = zip(*rows)
    for rlo, rhi, ethr in ((0.02, 0.06, 0.45), (0.02, 0.08, 0.50),
                           (0.03, 0.06, 0.45), (0.02, 0.10, 0.60)):
        m = (w["actual_rng"] >= rlo) & (w["actual_rng"] <= rhi) & (w["actual_er"] < ethr)
        full = compound(w.loc[m, "ret"])
        b = w[w["year"].isin(TEST_YEARS)]
        mb = m[w["year"].isin(TEST_YEARS)]
        blind = compound(b.loc[mb, "ret"])
        print(f"  rng∈[{rlo},{rhi}] ER<{ethr}: n={int(m.sum()):3d} "
              f"full={full:+8.2f}% blind23-26={blind:+8.2f}% "
              f"avg/week={w.loc[m,'ret'].mean()*100:+.3f}%")
    print(f"\ndone")


if __name__ == "__main__":
    main()
