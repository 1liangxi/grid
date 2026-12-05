"""Compare existing partial features, price-action features, and combined."""

from __future__ import annotations

import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import (  # noqa: E402
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402
from backtest_intraday_partial_auc import partial_features_for_symbol  # noqa: E402
from backtest_new_features_auc import auc_for  # noqa: E402
from backtest_price_action_features_auc import partial_features as pa_partial_features  # noqa: E402


def main() -> None:
    t0 = time.time()
    horizons = (6, 12, 24)
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        base = partial_features_for_symbol(sym, horizons)
        pa = pa_partial_features(sym, horizons)

        merged = df[["start", "year", "profit", "calm"]].copy()
        for hh in horizons:
            pf = base[[c for c in base.columns if c.startswith(f"p{hh}_")]].copy()
            paf = pa[hh].copy()
            paf.columns = [f"p{hh}_pa_{c}" for c in paf.columns]
            merged = pd.concat([merged.reset_index(drop=True), pf.reset_index(drop=True), paf.reset_index(drop=True)], axis=1)

        print(f"\n=== {sym}: partial vs PA vs combined ===", flush=True)
        for hh in horizons:
            base_feats = [c for c in merged.columns if c.startswith(f"p{hh}_") and "pa_" not in c]
            pa_feats = [c for c in merged.columns if c.startswith(f"p{hh}_pa_")]
            comb = base_feats + pa_feats
            print(f"  {hh}h:", flush=True)
            for label in ("calm", "profit"):
                b = auc_for(merged, base_feats, label)
                p = auc_for(merged, pa_feats, label)
                c = auc_for(merged, comb, label)
                print(
                    f"    {label:6s}: partial={b['auc']:.3f} top20={b['top20']:.0f}% | "
                    f"PA={p['auc']:.3f} top20={p['top20']:.0f}% | "
                    f"combined={c['auc']:.3f} top20={c['top20']:.0f}%"
                )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
