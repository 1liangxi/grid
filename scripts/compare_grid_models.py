"""Compare grid models on identical weekend sessions:

  A: full-band backtest (existing run_session)      - price may buy ANY level it falls through
  B: bot's actual long-mode logic                   - buys only on levels seeded below the anchor
  C: B + fill-missing                               - missing below-mid levels bought on first dip

Quantifies how much the "dead upper half" costs vs the backtest assumption.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_grid import (  # noqa: E402
    build_sessions,
    run_long_live,
    run_neutral_live,
    run_session,
    CN_TZ,
)
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402
from backtest_risk import prior_week_returns  # noqa: E402

CAP = 10_000.0
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def agg(results: list[dict]) -> dict:
    r = pd.DataFrame(results)
    return {
        "sessions": len(r),
        "avg_pnl_pct": round(float(r["net_pnl_pct"].mean()), 3),
        "win_rate_pct": round(float((r["net_pnl"] > 0).mean() * 100), 1),
        "total_pnl": round(float(r["net_pnl"].sum()), 1),
        "worst_pct": round(float(r["net_pnl_pct"].min()), 2),
        "max_dd_pct": round(float(r["max_dd_pct"].max()), 2),
        "avg_round_trips": round(float(r["round_trips"].mean()), 1),
        "avg_fees": round(float(r["fees"].mean()), 1),
        "stops": int(r["stopped"].sum()),
    }


def main() -> None:
    df = pd.read_csv(os.path.join(ROOT, "data", "btc_perp_15m.csv"), parse_dates=["ts_utc", "ts_cn"])
    df = df.sort_values("ts_utc").reset_index(drop=True)
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    prior = prior_week_returns(df, sessions)

    res_a, res_b, res_c, res_n = [], [], [], []
    for i, (_, _, sub) in enumerate(sessions):
        if prior[i] > 7.0:
            continue
        res_a.append(
            run_session(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, FUNDING, 0.02)
        )
        res_b.append(
            run_long_live(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, FUNDING, 0.02)
        )
        res_c.append(
            run_long_live(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, FUNDING, 0.02, fill_missing=True)
        )
        res_n.append(
            run_neutral_live(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, FUNDING, 0.02)
        )

    a, b, c, n = agg(res_a), agg(res_b), agg(res_c), agg(res_n)
    rows = [
        ("A 全区间回测（现有）", a),
        ("B long 实盘逻辑", b),
        ("C B + 补层", c),
        ("N 中性双向(单向持仓)", n),
    ]
    print(f"{'模型':<18}{'周数':>4}{'平均%/周':>9}{'胜率%':>7}{'累计U':>8}{'最差%':>8}{'回撤%':>7}{'往返/周':>8}{'手续费/周':>9}{'止损':>4}")
    for label, r in rows:
        print(
            f"{label:<18}{r['sessions']:>4}{r['avg_pnl_pct']:>9.3f}{r['win_rate_pct']:>7.1f}"
            f"{r['total_pnl']:>8.1f}{r['worst_pct']:>8.2f}{r['max_dd_pct']:>7.2f}"
            f"{r['avg_round_trips']:>8.1f}{r['avg_fees']:>9.1f}{r['stops']:>4}"
        )
    print()
    print(f"B vs A 差距：平均 {b['avg_pnl_pct'] - a['avg_pnl_pct']:+.3f}%/周，"
          f"累计 {b['total_pnl'] - a['total_pnl']:+.1f}U")
    print(f"C vs B（补层收益）：平均 {c['avg_pnl_pct'] - b['avg_pnl_pct']:+.3f}%/周，"
          f"累计 {c['total_pnl'] - b['total_pnl']:+.1f}U")
    print(f"N vs B（中性双向）：平均 {n['avg_pnl_pct'] - b['avg_pnl_pct']:+.3f}%/周，"
          f"累计 {n['total_pnl'] - b['total_pnl']:+.1f}U")


if __name__ == "__main__":
    main()
