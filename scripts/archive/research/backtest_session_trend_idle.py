"""Session-length trend leg during three-coin idle windows."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import load_1m  # noqa: E402
from backtest_identifiability_auc import load_base  # noqa: E402
from estimate_active_time import btc_intervals, eth_intervals, sol_intervals, union_seconds  # noqa: E402

TAKER_FEE = 0.0004


def in_intervals(ts, intervals):
    ms = int(ts.timestamp() * 1000)
    return any(s <= ms <= e for s, e in intervals)


def main() -> None:
    t0 = time.time()
    all_intervals = btc_intervals() + sol_intervals() + eth_intervals()
    total_rets = []
    total_trades = 0
    total_hours = 0.0
    all_trade_intervals = []
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_base(sym)
        df1m = load_1m(sym)
        rets = []
        trade_intervals = []
        trades = 0
        hours = 0.0
        for _, r in df.iterrows():
            if r["year"] not in (2023, 2024, 2025, 2026):
                continue
            if not in_intervals(r["start"], all_intervals):
                # idle session, use previous 72h close return as direction
                before = df1m[df1m["ts_cn"] < r["start"]]
                if len(before) < 72 * 60:
                    continue
                lookback = before.tail(72 * 60)
                prior_ret = float(lookback["close"].iloc[-1] / lookback["close"].iloc[0] - 1)
                if abs(prior_ret) < 0.005:
                    continue
                side = 1.0 if prior_ret > 0 else -1.0
                sub = df1m[
                    (df1m["ts_cn"] >= r["start"])
                    & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
                ]
                if len(sub) < 500:
                    continue
                entry = float(sub["open"].iloc[0])
                exitp = float(sub["close"].iloc[-1])
                gross = side * (exitp / entry - 1)
                ret = gross - 2 * TAKER_FEE
                rets.append(ret)
                start_ms = int(r["start"].tz_convert("UTC").timestamp() * 1000)
                trade_intervals.append((start_ms, start_ms + 3 * 86_400_000))
                trades += 1
                hours += 72.0
        if rets:
            cum = float((1 + np.array(rets)).prod() - 1) * 100
        else:
            cum = 0.0
        eq = (1 + np.array(rets)).cumprod() if rets else np.array([1.0])
        peak = np.maximum.accumulate(eq)
        dd = float(np.max((peak - eq) / peak) * 100) if len(rets) else 0.0
        print(
            f"{sym}: trades={trades} cum={cum:+.2f}% dd={dd:4.2f}% hours={hours:.0f}",
            flush=True,
        )
        total_rets.extend(rets)
        total_trades += trades
        total_hours += hours
        all_trade_intervals.extend(trade_intervals)
    if total_rets:
        cum = float((1 + np.array(total_rets)).prod() - 1) * 100
    else:
        cum = 0.0
    eq = (1 + np.array(total_rets)).cumprod() if total_rets else np.array([1.0])
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100) if total_rets else 0.0
    print(
        f"\nTOTAL: trades={total_trades} cum={cum:+.2f}% dd={dd:4.2f}% hours={total_hours:.0f}",
        flush=True,
    )
    grid_intervals = btc_intervals() + sol_intervals() + eth_intervals()
    combined = grid_intervals + all_trade_intervals
    start_ms = int(pd.Timestamp("2023-01-01", tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp("2026-08-15", tz="UTC").timestamp() * 1000)
    window_h = (end_ms - start_ms) / 3_600_000
    combined_union_h = union_seconds(combined) / 3_600_000
    print(f"combined grid+session-trend coverage={combined_union_h/window_h*100:.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
