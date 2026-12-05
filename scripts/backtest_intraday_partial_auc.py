"""How much information about final session calm/profit is available after
6h/12h/24h of the session?

This is a diagnostic, not a strategy.  If partial-path AUC is high, dynamic
kill/continue rules are the right lever.  If it is low, the problem is not
just the entry model.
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

from backtest_calm_ml import load_1m  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402
from backtest_new_features_auc import auc_for  # noqa: E402


def partial_features_for_symbol(symbol: str, horizons: tuple[int, ...]) -> pd.DataFrame:
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    df = prepare(symbol, btc)
    df["profit"] = (df["ret"] > 0).astype(int)
    df1m = load_1m(symbol)

    all_parts = []
    for hh in horizons:
        rows = []
        for _, r in df.iterrows():
            start = r["start"]
            cutoff = start + timedelta(hours=hh)
            sub = df1m[
                (df1m["ts_cn"] >= start)
                & (df1m["ts_cn"] < cutoff)
            ]
            if len(sub) < max(60, hh * 30):
                rows.append({"start": start, "year": r["year"], "profit": r["profit"], "calm": r["calm"]})
                continue
            start_price = float(sub["open"].iloc[0])
            close = float(sub["close"].iloc[-1])
            high = float(sub["high"].max())
            low = float(sub["low"].min())
            rng_so_far = (high - low) / start_price
            ret_so_far = close / start_price - 1
            h1 = sub.set_index("ts_utc").resample("1h").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last"}
            ).dropna()
            if len(h1) < 2:
                rows.append({"start": start, "year": r["year"], "profit": r["profit"], "calm": r["calm"]})
                continue
            lr = np.log(h1["close"] / h1["close"].shift(1)).dropna()
            er = float(abs(lr.sum()) / lr.abs().sum()) if lr.abs().sum() > 0 else 0.0
            rng72 = float(r["rng72"]) if np.isfinite(r["rng72"]) else 0.04
            expected = max(rng72 * np.sqrt(hh / 72), 1e-9)
            row = {
                "start": start,
                "year": r["year"],
                "profit": r["profit"],
                "calm": r["calm"],
                f"p{hh}_rng": rng_so_far,
                f"p{hh}_ret": ret_so_far,
                f"p{hh}_er": er,
                f"p{hh}_rng_ratio": rng_so_far / expected,
                f"p{hh}_rng_remaining_ratio": (rng72 - rng_so_far) / rng72,
            }
            rows.append(row)
        part = pd.DataFrame(rows)
        all_parts.append(part)

    out = df[["start", "year", "profit", "calm"]].copy()
    for part in all_parts:
        cols = [c for c in part.columns if c not in ("start", "year", "profit", "calm")]
        m = out.merge(part[["start", "year"] + cols], on=["start", "year"], how="left")
        out = m
    return out


def main() -> None:
    t0 = time.time()
    horizons = (6, 12, 24)
    for sym in ("ETHUSDT", "SOLUSDT"):
        print(f"\n=== {sym}: partial-path information ===", flush=True)
        df = partial_features_for_symbol(sym, horizons)
        blind = df[df["year"].isin(TEST_YEARS)].copy()
        print(f"  blind sessions={len(blind)}", flush=True)
        for hh in horizons:
            feats = [c for c in df.columns if c.startswith(f"p{hh}_")]
            print(f"  {hh}h features:", feats, flush=True)
            for label in ("calm", "profit"):
                r = auc_for(df, feats, label)
                print(
                    f"    {label:6s}: partial AUC={r['auc']:.3f} "
                    f"top20={r['top20']:.0f}% base={r['base']:.0f}% n={r['n']}",
                    flush=True,
                )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
