"""Test price-action features in the entry model, with new fixed early stop."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_activity_earlystop_sol_eth import ml_deploy  # noqa: E402
from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached, sol_ml_deploy  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_price_action_features_auc import entry_features  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def summarize(df: pd.DataFrame, dep: np.ndarray, rets: np.ndarray, label: str) -> None:
    m = np.isin(df["year"].to_numpy(), (2023, 2024, 2025, 2026))
    r = rets[dep & m]
    cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
    win = float((r > 0).mean() * 100) if len(r) else np.nan
    false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
    fr = rets[false_mask]
    false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
    print(
        f"  {label:24s}: cum={cum:+8.2f}% win={win:4.0f}% "
        f"false={false_cum:+8.2f}% n={int((dep&m).sum())}"
    )


def main() -> None:
    t0 = time.time()
    btc = load_cached("BTCUSDT")
    for sym, min_hours, rm, er in (
        ("SOLUSDT", 12, 1.25, 0.80),
        ("ETHUSDT", 8, 1.25, 0.75),
    ):
        print(f"\n=== {sym}: PA entry ===", flush=True)
        df = prepare(sym, btc)
        pa = entry_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), pa], axis=1)

        if sym == "SOLUSDT":
            current_dep, _ = sol_ml_deploy(df)
        else:
            current_dep, _ = eth_cross_deploy(df)
        base_feats = FEATURES + FUND_ALL
        pa_feats = base_feats + list(pa.columns)
        pa_dep = ml_deploy(df, pa_feats)

        summarize(df, current_dep, df["ret"].to_numpy(), "current full")
        summarize(df, pa_dep, df["ret"].to_numpy(), "PA entry full")
        cur_early = early_returns_for_params(df, current_dep, sym, min_hours, rm, er)
        pa_early = early_returns_for_params(df, pa_dep, sym, min_hours, rm, er)
        summarize(df, current_dep, cur_early, "current + fixed early")
        summarize(df, pa_dep, pa_early, "PA entry + fixed early")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
