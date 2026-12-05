"""Compare grid widths sized to observed weekend ranges (15m vs 5m)."""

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

H = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CAP = DEFAULT["capital"]


def run_config(df, rp, nl, stop, skip_up):
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    prior7 = prior_week_returns(df, sessions)
    pnls, dds, invs, trips, stops = [], [], [], 0, 0
    for i, (_, _, sub) in enumerate(sessions):
        if skip_up is not None and prior7[i] > skip_up:
            continue
        r = run_session(sub, CAP, nl, rp, MAKER_FEE, TAKER_FEE, H, stop_buffer=stop)
        pnls.append(r["net_pnl"])
        dds.append(r["max_dd_pct"])
        invs.append(r["avg_inv_notional"] / CAP * 100)
        trips += r["round_trips"]
        stops += 1 if r["stopped"] else 0
    return {
        "avg_pct": sum(pnls) / len(pnls) / CAP * 100,
        "win": sum(1 for p in pnls if p > 0) / len(pnls) * 100,
        "worst": min(pnls) / CAP * 100,
        "max_dd": max(dds),
        "avg_inv": sum(invs) / len(invs),
        "trips": trips,
        "stops": stops,
    }


def main():
    df15 = pd.read_csv(os.path.join(ROOT, "data", "btc_perp_15m.csv"), parse_dates=["ts_utc", "ts_cn"])
    df5 = pd.read_csv(os.path.join(ROOT, "data", "btc_perp_5m.csv"), parse_dates=["ts_utc", "ts_cn"])
    configs = [
        ("±3.0%/21层(现用)", 0.03, 21),
        ("±2.0%/21层", 0.02, 21),
        ("±1.5%/21层", 0.015, 21),
        ("±1.5%/31层", 0.015, 31),
        ("±2.0%/31层", 0.02, 31),
    ]
    print(
        f"{'配置':<16}{'周期':<5}{'口径':<8}{'平均/周%':>8}{'胜率%':>6}{'最差%':>7}{'回撤%':>7}"
        f"{'平均库存%':>9}{'成交':>6}{'止损':>4}"
    )
    for label, rp, nl in configs:
        for tag, df in (("15m", df15), ("5m", df5)):
            base = run_config(df, rp, nl, 0.0, None)
            filt = run_config(df, rp, nl, 0.02, 7.0)
            for scope, r in (("原始", base), ("过滤", filt)):
                print(
                    f"{label:<16}{tag:<5}{scope:<8}{r['avg_pct']:>8.3f}{r['win']:>6.1f}"
                    f"{r['worst']:>7.2f}{r['max_dd']:>7.2f}{r['avg_inv']:>9.1f}{r['trips']:>6}{r['stops']:>4}"
                )
        print()


if __name__ == "__main__":
    main()
