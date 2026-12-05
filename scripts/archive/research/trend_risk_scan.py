"""Trend leg (Donchian+ATR) with Turtle-style risk sizing scan (BTC/ETH)."""

from __future__ import annotations

import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import (  # noqa: E402
    load_1m,
    build_features,
    run_trend_trades,
    trend_daily_equity,
    weekly_returns,
    stats_from_weeks,
    print_split,
)


def main() -> None:
    symbol = sys.argv[1] if len(sys.argv) > 1 else "BTCUSDT"
    df1m = load_1m(symbol)
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)
    start = df1m["ts_utc"].min()
    end = df1m["ts_utc"].max()

    for risk in (0.005, 0.01, 0.02, 0.03):
        trades = run_trend_trades(h, f, risk_pct=risk)
        wr = weekly_returns(trend_daily_equity(trades, start, end))
        print(f"\n--- {symbol} risk={risk*100:.1f}%  trades={len(trades)} ---")
        for year in (2025, 2026, None):
            w = wr if year is None else wr[wr.index.year == year]
            st = stats_from_weeks(w)
            st["n"] = sum(1 for t in trades if year is None or t["exit_day"].year == year)
            print(f"  {year or 'all'}: cum={st['cum']*100:+.2f}% avg={st['avg']*100:+.3f}% win={st['win']*100:.1f}% dd={st['maxdd']*100:.2f}% n={st['n']}")


if __name__ == "__main__":
    main()
