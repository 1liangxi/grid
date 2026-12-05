"""ETH supply as a risk switch, not an entry filter."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_eth_exchange_supply_auc import supply_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402

CAP = 10_000.0
NL = 10
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
TEST_YEARS = (2023, 2024, 2025, 2026)


def metrics(df, dep, rets):
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    years = {}
    for y in TEST_YEARS:
        idx = (df["year"] == y).to_numpy() & dep
        rr = rets[idx]
        years[y] = round(float((1 + rr).prod() - 1) * 100 if len(rr) else 0.0, 2)
    return cum, false_cum, years


def simulate_dynamic(df, dep, df1m, rank_col, condition, strict_params):
    rets = np.full(len(df), np.nan)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    for i in df.index[dep & m]:
        r = df.loc[i]
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
        val = r[rank_col]
        if pd.notna(val) and condition(val):
            min_hours, range_mult, er_thr = strict_params
        else:
            min_hours, range_mult, er_thr = 8, 1.25, 0.70
        kt = kill_time(sub, float(r["rng72"]), min_hours, range_mult, er_thr)
        if kt is not None:
            sub = sub[sub["ts_utc"] <= kt]
        if len(sub) < 60:
            continue
        width = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub),
            CAP,
            NL,
            width,
            MAKER_FEE,
            TAKER_FEE,
            FUNDING,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode="both_pay",
            lock_levels=6,
            disaster_buffer=0.06,
        )
        rets[i] = res["net_pnl_pct"] / 100.0
    return rets


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    eth = prepare("ETHUSDT", btc)
    sf = supply_features(eth).reset_index(drop=True)
    eth = pd.concat([eth.reset_index(drop=True), sf], axis=1)
    eth["flow30_rank"] = eth["eth_ex_flow30"].rolling(52, min_periods=20).rank(pct=True).shift(1)
    eth["flow_rank"] = eth["eth_ex_flow"].rolling(52, min_periods=20).rank(pct=True).shift(1)
    cur_dep, eth = eth_cross_deploy(eth)
    cur_dep = cur_dep & (eth["pos10"] <= 0.90).to_numpy()
    eth1m = load_1m("ETHUSDT")

    variants = [
        ("baseline", None, None, None),
        ("flow30_high>=0.75", "flow30_rank", lambda x: x >= 0.75, (8, 1.0, 0.65)),
        ("flow30_high>=0.90", "flow30_rank", lambda x: x >= 0.90, (8, 1.0, 0.65)),
        ("flow_high>=0.75", "flow_rank", lambda x: x >= 0.75, (8, 1.0, 0.65)),
        ("flow30_low<=0.25", "flow30_rank", lambda x: x <= 0.25, (8, 1.0, 0.65)),
    ]
    print("=== ETH supply risk switch ===", flush=True)
    for name, col, cond, strict in variants:
        if col is None:
            from backtest_fixed_kill_re_er_scan import early_returns_for_params
            rets = early_returns_for_params(eth, cur_dep, "ETHUSDT", 8, 1.25, 0.70)
        else:
            rets = simulate_dynamic(eth, cur_dep, eth1m, col, cond, strict)
        cum, false_cum, years = metrics(eth, cur_dep, rets)
        print(
            f"  {name:20s}: cum={cum:+7.2f}% false={false_cum:+7.2f}% "
            f"years={years}",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
