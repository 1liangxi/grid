"""Experiment 6: final precision/coverage go/no-go summary.

Consolidates the strongest candidate masks from experiments 1-5 and prints
whether they meet the pre-registered thresholds:
  SOL precision >= 55%
  ETH precision >= 45%
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import overlay  # noqa: E402
from backtest_eth_statefollow_protocol import load_cached, state_follow_mask  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached as load_final  # noqa: E402
from backtest_final_compare import sol_ml_deploy  # noqa: E402
from backtest_oi_ratio_recent import build_flow_frame  # noqa: E402

TEST_YEARS = (2023, 2024, 2025, 2026)


def report(df, dep, label: str, rets=None) -> None:
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    depm = m & dep
    truem = m & (df["calm"] == 1).to_numpy()
    hit = depm & truem
    n_dep = int(depm.sum())
    n_true = int(truem.sum())
    n_hit = int(hit.sum())
    prec = n_hit / n_dep * 100 if n_dep else 0.0
    cov = n_hit / n_true * 100 if n_true else 0.0
    if rets is None:
        r = df.loc[depm, "ret"].to_numpy()
        cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    else:
        r = rets[depm]
        cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    print(
        f"  {label:24s}: cum={cum:+7.2f}% n={n_dep:3d} "
        f"precision={prec:4.0f}% coverage={cov:4.0f}%"
    )


def sol_summary() -> None:
    df0 = load_final("SOLUSDT")
    dep, df = sol_ml_deploy(df0)
    flow = build_flow_frame("SOLUSDT", df["start"])
    df = df.merge(flow, on="start", how="left")
    report(df, dep, "SOL ML baseline")
    veto = (
        (np.abs(df["oi_z_7d"]) > 2.0)
        | (np.abs(df["ls_z_7d"]) > 2.0)
        | (df["buy_rank_7d"] > 0.90)
        | (df["buy_rank_7d"] < 0.10)
        | (df["fnd7_abs"] > 0.0002)
    ).fillna(False).to_numpy()
    report(df, dep & ~veto, "SOL ML + external veto")


def eth_summary() -> None:
    df0 = load_final("ETHUSDT")
    raw, df = eth_cross_deploy(df0)
    dep = overlay(df, raw)
    report(df, dep, "ETH cross+stable overlay")

    base = load_cached("ETHUSDT").sort_values("start").reset_index(drop=True)
    state_dep = state_follow_mask(base)
    report(base, state_dep, "ETH state-follow")


def main() -> None:
    t0 = time.time()
    print("=== Final go/no-go summary ===")
    sol_summary()
    eth_summary()
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
