"""Live-config validation for the lockdown (装死) mode.

Matches the real bot: 18 levels, weekly re-anchored adaptive 72h width,
lockdown threshold 5/6/7 levels, optional 6% disaster stop.
Also converts weekly results to the live account view
(notional 2400U, balance 400U, 10x) to answer the margin/liquidation question.

Usage:
  python scripts/grid_live_config_test.py --weeks 6   # smoke
  python scripts/grid_live_config_test.py             # full
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import build_features, build_weeks, load_1m  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import (  # noqa: E402
    run_neutral_baseline_arr,
    run_neutral_lockdown,
    to_arrays,
)

CAP = 10_000.0
NL = 18
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
ER_GATE = 0.30

# live account mapping
LIVE_NOTIONAL = 2400.0
LIVE_BALANCE = 400.0
LIVE_LEVERAGE = 10.0


def run_config(weeks_rows, engine, kw):
    rows = []
    for w in weeks_rows:
        res = engine(
            w["arr"], CAP, NL, w["rp"], MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.02, skip_band=0.25, funding_mode="both_pay", **kw,
        )
        rows.append(
            {
                "week_start": w["week_start"],
                "year": w["year"],
                "er24": w["er24"],
                "bh": w["bh"],
                "ret": res["net_pnl_pct"] / 100.0,
                "trips": res["round_trips"],
                "stopped": res["stopped"],
                "max_inv_notional": res.get("max_inv_notional", 0.0),
                "max_short_notional": res.get("max_short_notional", 0.0),
            }
        )
    return rows


def summarize(rows, live=False):
    if not rows:
        return None
    rets = pd.Series([r["ret"] for r in rows])
    eq = (1 + rets).cumprod()
    dd = float(((eq - eq.cummax()) / eq.cummax()).min())
    pct_scale = LIVE_NOTIONAL / LIVE_BALANCE if live else 1.0
    return {
        "n": len(rows),
        "cum_pct": float((1 + rets).prod() - 1) * 100,
        "avg_pct": float(rets.mean()) * 100,
        "win": float((rets > 0).mean()) * 100,
        "maxdd_pct": dd * 100,
        "worst_week_pct": float(rets.min()) * 100,
        "worst_live_pct": float(rets.min()) * 100 * pct_scale,
        "stops": sum(1 for r in rows if r["stopped"]),
        "max_inv_pct": max(r["max_inv_notional"] for r in rows) / CAP * 100,
        "max_short_pct": max(r["max_short_notional"] for r in rows) / CAP * 100,
    }


def print_rows(title, rows):
    print(f"\n=== {title} ===")
    print(
        f"{'config':<30}{'n':>4}{'cum%':>8}{'maxDD%':>8}{'win%':>6}"
        f"{'worst%':>8}{'worst实盘%':>10}{'stops':>6}{'max名义%':>8}"
    )
    for label, s in rows:
        if s is None:
            continue
        print(
            f"{label:<30}{s['n']:>4}{s['cum_pct']:>8.2f}{s['maxdd_pct']:>8.2f}"
            f"{s['win']:>6.1f}{s['worst_week_pct']:>8.2f}{s['worst_live_pct']:>10.2f}"
            f"{s['stops']:>6}{s['max_inv_pct']:>8.1f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks", type=int, default=None)
    args = parser.parse_args()
    t0 = time.time()

    df1m = load_1m("BTCUSDT")
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)
    weeks = build_weeks(df1m, h, f, max_weeks=args.weeks, nl=NL)
    weeks_rows = []
    for ws in weeks["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        weeks_rows.append(
            {
                "week_start": ws,
                "year": ws.year,
                "er24": float(weeks.loc[weeks["week_start"] == ws, "er24"].iloc[0]),
                "rp": float(weeks.loc[weeks["week_start"] == ws, "rp"].iloc[0]),
                "bh": float(weeks.loc[weeks["week_start"] == ws, "bh"].iloc[0]),
                "arr": to_arrays(sub),
            }
        )
    print(f"weeks={len(weeks_rows)}  levels={NL}")

    configs = [
        ("基线 2%止损", run_neutral_baseline_arr, {}),
        ("装死5层 无止损", run_neutral_lockdown, {"lock_levels": 5}),
        ("装死6层 无止损", run_neutral_lockdown, {"lock_levels": 6}),
        ("装死7层 无止损", run_neutral_lockdown, {"lock_levels": 7}),
        ("装死6层 +6%灾难", run_neutral_lockdown, {"lock_levels": 6, "disaster_buffer": 0.06}),
        ("装死6层 +8%灾难", run_neutral_lockdown, {"lock_levels": 6, "disaster_buffer": 0.08}),
    ]
    results = {}
    for label, engine, kw in configs:
        results[label] = run_config(weeks_rows, engine, kw)

    for year in (2024, 2025, 2026, None):
        yr_label = year or "2025+2026"
        for gate, gate_label in ((False, "24/7"), (True, f"ER<{ER_GATE}")):
            rows = []
            for label, wk_rows in results.items():
                sel = [r for r in wk_rows if (year is None or r["year"] == year)]
                if gate:
                    sel = [r for r in sel if r["er24"] < ER_GATE]
                rows.append((label, summarize(sel, live=True)))
            print_rows(f"{yr_label} · {gate_label}（实盘口径：2400名义/400余额/10x）", rows)

    # weekly detail for the recommended config (lockdown6 + 6% disaster)
    detail = results["装死6层 +6%灾难"]
    df = pd.DataFrame(detail)
    df["live_ret_pct"] = df["ret"] * LIVE_NOTIONAL / LIVE_BALANCE * 100
    df["max_inv_live_u"] = df["max_inv_notional"] / CAP * LIVE_NOTIONAL
    df = df.sort_values("live_ret_pct")
    print("\n=== 装死6层+6%灾难 · 最差 8 周（实盘视角） ===")
    show = df.head(8)[
        ["week_start", "bh", "ret", "live_ret_pct", "max_inv_live_u", "stopped"]
    ].copy()
    show["week_start"] = show["week_start"].dt.strftime("%Y-%m-%d")
    show["bh"] = (show["bh"] * 100).round(2)
    show["ret"] = (show["ret"] * 100).round(2)
    show["live_ret_pct"] = show["live_ret_pct"].round(2)
    show["max_inv_live_u"] = show["max_inv_live_u"].round(0)
    print(show.to_string(index=False))

    out = os.path.join(ROOT, "output", "grid_live_config_weekly.csv")
    df.to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
