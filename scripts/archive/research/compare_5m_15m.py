"""Compare the weekend grid backtest on 15m vs 5m candles (same engine)."""

from __future__ import annotations

import os
import sys
from datetime import datetime

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_grid import build_sessions, run_session, CN_TZ, DEFAULT  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402
from backtest_risk import prior_week_returns  # noqa: E402

BASELINE_HOURLY = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CAP = DEFAULT["capital"]
NL = DEFAULT["n_levels"]
RP = DEFAULT["range_pct"]


def run_all(df):
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    prior7 = prior_week_returns(df, sessions)
    out = {}
    for label, skip_up, stop in [
        ("baseline", None, 0.0),
        ("stop2", None, 0.02),
        ("skip_up7", 7.0, 0.0),
        ("skip_up7+stop2", 7.0, 0.02),
    ]:
        pnls, dds, stops, trips = [], [], 0, 0
        for i, (_, _, sub) in enumerate(sessions):
            if skip_up is not None and prior7[i] > skip_up:
                continue
            r = run_session(
                sub, CAP, NL, RP, MAKER_FEE, TAKER_FEE, BASELINE_HOURLY, stop_buffer=stop
            )
            pnls.append(r["net_pnl"])
            dds.append(r["max_dd_pct"])
            stops += 1 if r["stopped"] else 0
            trips += r["round_trips"]
        out[label] = {
            "n": len(pnls),
            "total": sum(pnls),
            "avg_pct": sum(pnls) / len(pnls) / CAP * 100,
            "win": sum(1 for p in pnls if p > 0) / len(pnls) * 100,
            "worst": min(pnls) / CAP * 100,
            "max_dd": max(dds),
            "stops": stops,
            "trips": trips,
        }
    return out


def main():
    df15 = pd.read_csv(os.path.join(ROOT, "data", "btc_perp_15m.csv"), parse_dates=["ts_utc", "ts_cn"])
    df5 = pd.read_csv(os.path.join(ROOT, "data", "btc_perp_5m.csv"), parse_dates=["ts_utc", "ts_cn"])
    r15 = run_all(df15)
    r5 = run_all(df5)

    print(f"{'配置':<16} {'周期':<5} {'周数':>3} {'累计U':>8} {'平均/周%':>8} {'胜率%':>6} {'最差%':>6} {'回撤%':>6} {'止损':>4} {'成交':>6}")
    for label in r15:
        for tag, r in (("15m", r15[label]), ("5m", r5[label])):
            print(
                f"{label:<16} {tag:<5} {r['n']:>3} {r['total']:>8.1f} {r['avg_pct']:>8.3f} "
                f"{r['win']:>6.1f} {r['worst']:>6.2f} {r['max_dd']:>6.2f} {r['stops']:>4} {r['trips']:>6}"
            )
        print()


if __name__ == "__main__":
    main()
