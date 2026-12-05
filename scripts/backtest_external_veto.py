"""Experiment 5: use external OI / long-short / funding as veto filters.

Keeps current SOL/ETH entry masks fixed.  At each deployed session start we
compute causal 7d OI z-score, long-short ratio z-score and funding extremes,
then drop sessions that look crowded or unstable.
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import overlay  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_oi_ratio_recent import build_flow_frame  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)


def metrics(df, dep, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    r = df.loc[depm, "ret"].to_numpy()
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    win = float((r > 0).mean() * 100) if len(r) else np.nan
    false = df.loc[depm & (df["calm"] == 0).to_numpy(), "ret"].to_numpy()
    false_cum = float((1 + false).prod() - 1) * 100 if len(false) else 0.0
    print(
        f"  {label:22s}: cum={cum:+7.2f}% n={int(depm.sum()):3d} "
        f"win={win:4.0f}% false_ret={false_cum:+7.2f}%"
    )


def run(symbol: str) -> None:
    df0 = load_cached(symbol)
    if symbol == "SOLUSDT":
        dep, df = sol_ml_deploy(df0)
    else:
        raw, df = eth_cross_deploy(df0)
        dep = overlay(df, raw)
    flow = build_flow_frame(symbol, df["start"])
    df = df.merge(flow, on="start", how="left")
    print(f"\n=== {symbol} ===")
    metrics(df, dep, "baseline")

    veto_oi = np.abs(df["oi_z_7d"]) > 2.0
    veto_ls = np.abs(df["ls_z_7d"]) > 2.0
    veto_buy = (df["buy_rank_7d"] > 0.90) | (df["buy_rank_7d"] < 0.10)
    veto_fund = df["fnd7_abs"] > 0.0002
    for name, veto in (
        ("OI extreme", veto_oi),
        ("LS extreme", veto_ls),
        ("buy extreme", veto_buy),
        ("funding extreme", veto_fund),
    ):
        metrics(df, dep & ~veto.fillna(False).to_numpy(), f"veto {name}")
    metrics(
        df,
        dep
        & ~(veto_oi | veto_ls | veto_buy | veto_fund).fillna(False).to_numpy(),
        "veto combined",
    )


def main() -> None:
    t0 = time.time()
    print("=== Experiment 5: external veto filters ===")
    run("SOLUSDT")
    run("ETHUSDT")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
