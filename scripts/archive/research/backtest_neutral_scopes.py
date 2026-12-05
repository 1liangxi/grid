"""Neutral (one-way dual) backtest by regime: weekend / weekday / all windows."""

from __future__ import annotations

import os
import sys
from datetime import datetime

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_grid import build_sessions, run_long_live, run_neutral_live, CN_TZ  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402
from backtest_risk import prior_week_returns  # noqa: E402

CAP = 10_000.0
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def agg(results: list[dict]) -> dict:
    r = pd.DataFrame(results)
    return {
        "n": len(r),
        "avg_pnl_pct": round(float(r["net_pnl_pct"].mean()), 3),
        "win": round(float((r["net_pnl"] > 0).mean() * 100), 1),
        "total": round(float(r["net_pnl"].sum()), 1),
        "worst": round(float(r["net_pnl_pct"].min()), 2),
        "dd": round(float(r["max_dd_pct"].max()), 2),
        "trips": round(float(r["round_trips"].mean()), 1),
        "fees": round(float(r["fees"].mean()), 1),
        "max_short": round(float(r.get("max_short_notional", pd.Series([0.0] * len(r))).max()) / CAP * 100, 1),
    }


def main() -> None:
    df = pd.read_csv(os.path.join(ROOT, "data", "btc_perp_15m.csv"), parse_dates=["ts_utc", "ts_cn"])
    df = df.sort_values("ts_utc").reset_index(drop=True)
    now = datetime.now(CN_TZ)

    weekend = build_sessions(df, weekday_start=5, length_days=2, end_before=now)
    weekday5 = build_sessions(df, weekday_start=1, length_days=5, end_before=now)
    week7 = build_sessions(df, weekday_start=1, length_days=7, end_before=now)

    scopes = [
        ("周末（周六-周一 2天窗口）", weekend),
        ("工作日 5天（周一-周六窗口）", weekday5),
        ("整周 7天（周一-下周一窗口）", week7),
    ]
    print(f"{'场景':<28}{'窗口数':>5}{'平均%/窗口':>9}{'胜率%':>7}{'累计U':>8}{'最差%':>8}{'回撤%':>7}{'往返/窗':>8}{'手续费/窗':>9}{'最大空单%':>9}")
    for label, sessions in scopes:
        prior = prior_week_returns(df, sessions)
        for side_name, fn in (("中性", run_neutral_live), ("long", run_long_live)):
            res = [
                fn(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, FUNDING, 0.02)
                for i, (_, _, sub) in enumerate(sessions)
                if prior[i] <= 7.0
            ]
            a = agg(res)
            print(
                f"{label+' · '+side_name:<28}{a['n']:>5}{a['avg_pnl_pct']:>9.3f}{a['win']:>7.1f}"
                f"{a['total']:>8.1f}{a['worst']:>8.2f}{a['dd']:>7.2f}{a['trips']:>8.1f}"
                f"{a['fees']:>9.1f}{a['max_short']:>9.1f}"
            )
        print()


if __name__ == "__main__":
    main()
