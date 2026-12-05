"""Compare top-20% deployment returns for base vs PA entry."""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_price_action_features_auc import entry_features  # noqa: E402
from analyze_pa_entry_gap import train_and_threshold  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def main() -> None:
    btc = load_cached("BTCUSDT")
    for sym in ("SOLUSDT", "ETHUSDT"):
        print(f"\n=== {sym}: top20 by calm probability ===", flush=True)
        df = prepare(sym, btc)
        pa = entry_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), pa], axis=1)
        base_feats = FEATURES + FUND_ALL
        pa_feats = base_feats + list(pa.columns)
        print("year  base_n  pa_n  base_calm  pa_calm  base_ret  pa_ret")
        for ty in TEST_YEARS:
            p_base, _, _ = train_and_threshold(df, base_feats, ty)
            p_pa, _, _ = train_and_threshold(df, pa_feats, ty)
            te = df[df["year"] == ty]
            idx = te.index.to_numpy()
            k = max(1, int(len(idx) * 0.20))
            ib = idx[np.argsort(p_base)[-k:]]
            ip = idx[np.argsort(p_pa)[-k:]]
            rb = df.loc[ib, "ret"].to_numpy()
            rp = df.loc[ip, "ret"].to_numpy()
            cb = float((1 + rb).prod() - 1) * 100 if len(rb) else 0.0
            cp = float((1 + rp).prod() - 1) * 100 if len(rp) else 0.0
            calm_b = float(df.loc[ib, "calm"].mean() * 100)
            calm_p = float(df.loc[ip, "calm"].mean() * 100)
            print(
                f"{ty}  {len(ib):3d}  {len(ip):3d}  "
                f"{calm_b:4.0f}%  {calm_p:4.0f}%  {cb:+7.2f}%  {cp:+7.2f}%"
            )


if __name__ == "__main__":
    main()
