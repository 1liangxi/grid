"""Funding-rate stress for the three current candidates."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_detector_replacement_wf import overlay as wk_overlay  # noqa: E402
from backtest_early_stop_sol_eth import kill_time, load_1m  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
NL = 10
TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
NEW_TOP = ["dvol_ratio", "sc_reserve", "dvol_spread"]


def btc_table() -> pd.DataFrame:
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(
        df1m, f, rp_fixed=None, n_levels=NL, capital=CAP, feature_shift_hours=1
    )
    pw = []
    for ws in w["week_start"]:
        lo = ws - timedelta(days=7)
        sub = d[
            (d.index.tz_convert("Asia/Shanghai") >= lo)
            & (d.index.tz_convert("Asia/Shanghai") < ws)
        ]
        if len(sub) < 5:
            pw.append(np.nan)
            continue
        lr = sub["lr"]
        pw.append(float(abs(lr.sum()) / lr.abs().sum()) if lr.abs().sum() > 0 else 0.0)
    w["pw_er"] = pw
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    w["dep"] = wk_overlay(w, b0.to_numpy())
    m = np.isin(w["year"].to_numpy(), TEST_YEARS)
    return w.loc[m, ["week_start", "rng72", "dep"]].reset_index(drop=True)


def sol_table() -> pd.DataFrame:
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat(
        [sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv],
        axis=1,
    )
    dep, df = fixed_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + NEW_TOP)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    return df.loc[m, ["start", "rng72"]].assign(dep=dep[m]).reset_index(drop=True)


def eth_table() -> pd.DataFrame:
    btc = load_cached("BTCUSDT")
    eth = prepare("ETHUSDT", btc)
    raw, df = eth_cross_deploy(eth)
    dep = raw & (df["pos10"] <= 0.90).to_numpy()
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    return df.loc[m, ["start", "rng72"]].assign(dep=dep[m]).reset_index(drop=True)


def simulate_btc(df1m, table, rate, mode):
    rets = []
    for _, r in table[table["dep"]].iterrows():
        sub = df1m[
            (df1m["ts_cn"] >= r["week_start"])
            & (df1m["ts_cn"] < r["week_start"] + timedelta(days=7))
        ]
        if len(sub) < 1000:
            continue
        width = float(np.clip(r["rng72"], 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub),
            CAP,
            NL,
            width,
            MAKER_FEE,
            TAKER_FEE,
            rate,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode=mode,
            lock_levels=6,
            disaster_buffer=0.06,
        )
        rets.append(res["net_pnl_pct"] / 100.0)
    return np.array(rets)


def simulate_3d(df1m, table, min_hours, range_mult, er_thr, rate, mode):
    rets = []
    for _, r in table[table["dep"]].iterrows():
        sub = df1m[
            (df1m["ts_cn"] >= r["start"])
            & (df1m["ts_cn"] < r["start"] + timedelta(days=3))
        ]
        if len(sub) < 500:
            continue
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
            rate,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode=mode,
            lock_levels=6,
            disaster_buffer=0.06,
        )
        rets.append(res["net_pnl_pct"] / 100.0)
    return np.array(rets)


def print_metrics(name, r):
    if len(r) == 0:
        print(f"{name:20s}: no returns")
        return
    cum = float((1 + r).prod() - 1) * 100
    eq = (1 + r).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100)
    print(f"{name:20s}: cum={cum:+7.2f}% dd={dd:.1f}% n={len(r)}")


def main() -> None:
    t0 = time.time()
    btc_tab = btc_table()
    sol_tab = sol_table()
    eth_tab = eth_table()
    btc_1m = load_btc_1m()
    sol_1m = load_1m("SOLUSDT")
    eth_1m = load_1m("ETHUSDT")

    scenarios = [
        ("baseline +0.00125", 0.0000125, "both_pay"),
        ("zero", 0.0, "both_pay"),
        ("premium +0.00625", 0.0000625, "both_pay"),
        ("negative -0.00625", -0.0000625, "signed"),
    ]
    for name, rate, mode in scenarios:
        print(f"\n=== {name} ===", flush=True)
        print_metrics(
            "BTC",
            simulate_btc(btc_1m, btc_tab, rate, mode),
        )
        print_metrics(
            "SOL",
            simulate_3d(sol_1m, sol_tab, 12, 1.25, 0.80, rate, mode),
        )
        print_metrics(
            "ETH",
            simulate_3d(eth_1m, eth_tab, 8, 1.25, 0.70, rate, mode),
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
