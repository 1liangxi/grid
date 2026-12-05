# --- LOAD-BEARING despite the name ------------------------------
# Imported at MODULE IMPORT TIME by `live_trading/simulate_local.py`.
# Removing, renaming or moving this file breaks the live engine, not just
# a research script: the import sits at the top of the importing module,
# unconditionally, after `scripts/` is added to `sys.path`. The name says
# 'backtest' because that is how it started, not because that is all it is.
#
# Declared in `scripts/check_doc_truth.py` (LIVE_SURFACE_IMPORTS and
# DYNAMIC_REQUIREMENTS); a new cross-boundary import fails CI.
# --------------------------------------------------------------
"""Three-coin portfolio validation for current candidates.

Candidates:
  BTC weekly B0
  SOL C7 + DVOL_NO_SC
  ETH cross+pos10 + early-stop ER 0.70

Aggregates returns to monthly buckets so different cadences are comparable.
"""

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
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_stablecoin_dvol_auc import stablecoin_features  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from backtest_taker_features_auc import build_taker_features  # noqa: E402
from backtest_taker_sol_nested import BASE_FEATURES, fixed_ml_deploy  # noqa: E402
from regime_research import build_features  # noqa: E402

TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
SOL_EXTRA = ["dvol_ratio", "dvol_spread"]


def btc_returns() -> pd.DataFrame:
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(
        df1m, f, rp_fixed=None, n_levels=10, capital=10_000, feature_shift_hours=1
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
    dep = wk_overlay(w, b0.to_numpy())
    m = np.isin(w["year"].to_numpy(), TEST_YEARS)
    return pd.DataFrame(
        {
            "start": w.loc[m, "week_start"],
            "ret": w.loc[m, "ret"].to_numpy(),
            "dep": dep[m],
        }
    )


def sol_returns() -> pd.DataFrame:
    btc = load_cached("BTCUSDT")
    sol = prepare("SOLUSDT", btc)
    tf = build_taker_features("SOLUSDT", sol)
    sc = stablecoin_features(sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat(
        [sol.reset_index(drop=True), tf.reset_index(drop=True), sc.reset_index(drop=True), dv],
        axis=1,
    )
    dep, df = fixed_ml_deploy(sol, BASE_FEATURES + TAKER_C7 + SOL_EXTRA)
    rets = early_returns_for_params(df, dep, "SOLUSDT", 12, 1.25, 0.80)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    return pd.DataFrame(
        {"start": df.loc[m, "start"].to_numpy(), "ret": rets[m], "dep": dep[m]}
    )


def eth_returns() -> pd.DataFrame:
    btc = load_cached("BTCUSDT")
    eth = prepare("ETHUSDT", btc)
    raw, df = eth_cross_deploy(eth)
    dep = raw & (df["pos10"] <= 0.90).to_numpy()
    rets = early_returns_for_params(df, dep, "ETHUSDT", 8, 1.25, 0.70)
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    return pd.DataFrame(
        {"start": df.loc[m, "start"].to_numpy(), "ret": rets[m], "dep": dep[m]}
    )


def monthly_series(frame: pd.DataFrame, duration_days: int) -> pd.DataFrame:
    frame = frame.copy()
    frame = frame[frame["dep"]].dropna(subset=["ret"])
    frame["month"] = frame["start"].dt.tz_convert("Asia/Shanghai").dt.to_period("M")
    frame["days_in_month"] = frame["month"].dt.days_in_month
    g = frame.groupby("month")
    ret = g["ret"].apply(lambda r: float((1 + r).prod() - 1))
    count = g.size()
    days_in_month = g["days_in_month"].first()
    util = count * duration_days / days_in_month
    return pd.DataFrame({"ret": ret, "util": util})


def max_dd_from_returns(r: np.ndarray) -> float:
    eq = (1 + r).cumprod()
    if len(eq) == 0:
        return 0.0
    peak = np.maximum.accumulate(eq)
    return float(np.max((peak - eq) / peak) * 100)


def main() -> None:
    t0 = time.time()
    btc = btc_returns()
    sol = sol_returns()
    eth = eth_returns()
    print("rows", len(btc), len(sol), len(eth), flush=True)

    m_btc = monthly_series(btc, 7)
    m_sol = monthly_series(sol, 3)
    m_eth = monthly_series(eth, 3)
    months = sorted(set(m_btc.index) | set(m_sol.index) | set(m_eth.index))
    df = pd.DataFrame(index=months)
    for name, m in (("btc", m_btc), ("sol", m_sol), ("eth", m_eth)):
        df[name] = m["ret"].reindex(df.index).fillna(0.0)
        df[f"{name}_util"] = m["util"].reindex(df.index).fillna(0.0)

    print("\n=== standalone (monthly-compounded, 1x) ===", flush=True)
    for name in ("btc", "sol", "eth"):
        r = df[name].to_numpy()
        cum = float((1 + r).prod() - 1) * 100
        dd = max_dd_from_returns(r)
        util = float(df[f"{name}_util"].mean() * 100)
        print(
            f"  {name:3s}: cum={cum:+7.2f}% dd={dd:4.1f}% util={util:4.1f}%",
            flush=True,
        )

    df["equal_weight"] = df[["btc", "sol", "eth"]].mean(axis=1)
    r = df["equal_weight"].to_numpy()
    cum = float((1 + r).prod() - 1) * 100
    dd = max_dd_from_returns(r)
    print(
        f"\n=== equal-weight portfolio ==="
        f"\n  cum={cum:+.2f}% dd={dd:.2f}%",
        flush=True,
    )
    print("  equal-weight leverage scenarios (monthly return x lev):", flush=True)
    for lev in (3, 5):
        r_lev = df["equal_weight"].to_numpy() * lev
        cum_lev = float((1 + r_lev).prod() - 1) * 100
        dd_lev = max_dd_from_returns(r_lev)
        print(f"    {lev}x: cum={cum_lev:+.2f}% dd={dd_lev:.2f}%", flush=True)
    print("  monthly return correlations:", flush=True)
    print(df[["btc", "sol", "eth"]].corr().round(3).to_string(), flush=True)
    print("  yearly portfolio returns:", flush=True)
    for y in TEST_YEARS:
        rr = df.loc[[p for p in df.index if p.year == y], "equal_weight"].to_numpy()
        if len(rr):
            print(
                f"    {y}: {float((1+rr).prod()-1)*100:+.2f}%",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
