"""Audit remaining losses after current fixed early-stop rule."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import (  # noqa: E402
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def fixed_kill_return(df1m: pd.DataFrame, r: pd.Series) -> tuple[float, pd.Timestamp | None, int]:
    sub = df1m[
        (df1m["ts_cn"] >= r["start"])
        & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
    ]
    if len(sub) < 500:
        return float(r["ret"]), None, 0
    kt = kill_time(sub, float(r["rng72"]), 12, 1.5, 0.80)
    if kt is None:
        return float(r["ret"]), None, 0
    sub_until = sub[sub["ts_utc"] <= kt]
    if len(sub_until) < 60:
        return float(r["ret"]), None, 0
    rp = float(np.clip(r["rng72"], 0.02, 0.06))
    res = run_neutral_lockdown(
        to_arrays(sub_until),
        CAP,
        NL,
        rp,
        MAKER_FEE,
        TAKER_FEE,
        FUNDING,
        stop_buffer=0.0,
        skip_band=0.25,
        funding_mode="both_pay",
        lock_levels=6,
        disaster_buffer=0.06,
    )
    hours = int((kt.tz_convert("Asia/Shanghai") - r["start"]).total_seconds() // 3600)
    return res["net_pnl_pct"] / 100.0, kt, hours


def summarize_group(label: str, rows: list[dict]) -> None:
    if not rows:
        print(f"  {label:24s}: n=0")
        return
    rets = np.array([x["ret"] for x in rows])
    cum = float((1 + rets).prod() - 1) * 100
    win = float((rets > 0).mean() * 100)
    calm_rate = float(np.mean([x["calm"] for x in rows]) * 100)
    print(
        f"  {label:24s}: n={len(rows):3d} cum={cum:+8.2f}% win={win:4.0f}% "
        f"calm={calm_rate:3.0f}%"
    )


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        print(f"\n=== {sym}: fixed-kill failure audit ===", flush=True)
        df = prepare(sym, btc)
        if sym == "SOLUSDT":
            dep, _ = sol_ml_deploy(df)
        else:
            dep, _ = eth_cross_deploy(df)
        df1m = load_1m(sym)
        m = np.isin(df["year"].to_numpy(), TEST_YEARS)
        idx = df.index[dep & m]

        killed_true, killed_false, unkilled_true, unkilled_false = [], [], [], []
        kill_hours = []
        for i in idx:
            r = df.loc[i]
            ret, kt, hours = fixed_kill_return(df1m, r)
            row = {"ret": ret, "calm": bool(r["calm"]), "hours": hours, "full_ret": float(r["ret"])}
            if kt is not None:
                kill_hours.append(hours)
                if row["calm"]:
                    killed_true.append(row)
                else:
                    killed_false.append(row)
            else:
                if row["calm"]:
                    unkilled_true.append(row)
                else:
                    unkilled_false.append(row)

        summarize_group("killed true", killed_true)
        summarize_group("killed false", killed_false)
        summarize_group("unkilled true", unkilled_true)
        summarize_group("unkilled false", unkilled_false)
        if kill_hours:
            print(
                f"  kill hours: median={int(np.median(kill_hours))} "
                f"mean={np.mean(kill_hours):.1f} p10={np.percentile(kill_hours,10):.0f} "
                f"p90={np.percentile(kill_hours,90):.0f}"
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
