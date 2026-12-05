"""Stress the one-way neutral model: funding direction scenarios + tail weeks."""

from __future__ import annotations

import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_grid import build_sessions, run_long_live, run_neutral_live, CN_TZ  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_risk import prior_week_returns  # noqa: E402

CAP = 10_000.0


def agg(results: list[dict], capital: float = CAP) -> dict:
    r = pd.DataFrame(results)
    return {
        "avg_pnl_pct": round(float(r["net_pnl_pct"].mean()), 3),
        "win_rate_pct": round(float((r["net_pnl"] > 0).mean() * 100), 1),
        "total_pnl": round(float(r["net_pnl"].sum()), 1),
        "worst_pct": round(float(r["net_pnl_pct"].min()), 2),
        "max_dd_pct": round(float(r["max_dd_pct"].max()), 2),
        "funding_total": round(float(r["funding_total"].sum()), 1),
        "max_short_pct": round(float(r["max_short_notional"].max()) / capital * 100, 1),
        "round_trips": round(float(r["round_trips"].mean()), 1),
    }


def main() -> None:
    df = pd.read_csv(os.path.join(ROOT, "data", "btc_perp_15m.csv"), parse_dates=["ts_utc", "ts_cn"])
    df = df.sort_values("ts_utc").reset_index(drop=True)
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    prior = prior_week_returns(df, sessions)
    subs = [(s, sub) for i, (s, _, sub) in enumerate(sessions) if prior[i] <= 7.0]

    scenarios = [
        ("零资金费", 0.0, "both_pay"),
        ("基准利息 0.00125%/h（双边付息）", 0.0000125, "both_pay"),
        ("中等升水 0.00375%/h（多付空收）", 0.0000375, "signed"),
        ("持续升水 0.00625%/h（多付空收）", 0.0000625, "signed"),
        ("贴现 0.00375%/h（空付多收，中性不利）", 0.0000375, "short_pays"),
    ]
    print(f"{'资金费情景':<34}{'平均%/周':>9}{'胜率%':>7}{'累计U':>8}{'最差%':>8}{'回撤%':>7}{'资金费U':>8}{'最大空单%':>9}{'往返/周':>8}")
    for label, rate, mode in scenarios:
        res = [
            run_neutral_live(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, rate, 0.02, funding_mode=mode)
            for _, sub in subs
        ]
        a = agg(res)
        print(
            f"{label:<34}{a['avg_pnl_pct']:>9.3f}{a['win_rate_pct']:>7.1f}{a['total_pnl']:>8.1f}"
            f"{a['worst_pct']:>8.2f}{a['max_dd_pct']:>7.2f}{a['funding_total']:>8.1f}"
            f"{a['max_short_pct']:>9.1f}{a['round_trips']:>8.1f}"
        )

    print("\n== 中性 vs long：最强上涨周（空单腿压力测试）==")
    rows = []
    for start, sub in subs:
        ret = float(sub["close"].iloc[-1] / sub["open"].iloc[0] - 1) * 100
        b = run_long_live(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, 0.0000125, 0.02)
        n = run_neutral_live(sub, CAP, 21, 0.03, MAKER_FEE, TAKER_FEE, 0.0000125, 0.02)
        rows.append(
            {
                "date": start.strftime("%Y-%m-%d"),
                "ret": ret,
                "long": b["net_pnl_pct"],
                "neu": n["net_pnl_pct"],
                "neu_short": n["max_short_notional"] / CAP * 100,
                "neu_stop": n["stopped"],
            }
        )
    t = pd.DataFrame(rows).sort_values("ret", ascending=False)
    print(t.head(6).to_string(index=False))
    print("\n== 中性最差 5 周 ==")
    print(t.sort_values("neu").head(5).to_string(index=False))

    print("\n== 模型自检：纯下跌周中性应≈long ==")
    down = t[t["ret"] < -2]
    print(down[["date", "ret", "long", "neu", "neu_short"]].head(5).to_string(index=False))


if __name__ == "__main__":
    main()
