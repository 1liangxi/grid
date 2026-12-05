"""Fine ER sweep around the ETH candidate."""

from __future__ import annotations

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_final_compare import eth_cross_deploy, load_cached  # noqa: E402
from backtest_fixed_kill_re_er_scan import early_returns_for_params  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402


def main() -> None:
    btc = load_cached("BTCUSDT")
    df = prepare("ETHUSDT", btc)
    cur_dep, _ = eth_cross_deploy(df)
    dep = cur_dep & (df["pos10"] <= 0.90).to_numpy()
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    print("er_thr cum false years")
    for er in (0.65, 0.68, 0.70, 0.72, 0.75):
        rets = early_returns_for_params(df, dep, "ETHUSDT", 8, 1.25, er)
        r = rets[dep & m]
        cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
        false_mask = (dep & m) & (df["calm"] == 0).to_numpy()
        fr = rets[false_mask]
        false_cum = float((1 + fr).prod() - 1) * 100 if len(fr) else 0.0
        years = {y: round(float((1 + rets[(df["year"] == y).to_numpy() & dep]).prod() - 1) * 100 if len(rets[(df["year"] == y).to_numpy() & dep]) else 0.0, 2) for y in TEST_YEARS}
        print(f"{er:.2f} {cum:+7.2f} {false_cum:+7.2f} {years}")


if __name__ == "__main__":
    main()
