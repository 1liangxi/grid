"""AUC test for DefiLlama chain TVL features on ETH and SOL."""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402
from backtest_new_features_auc import auc_for  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_tvl(chain: str) -> pd.Series:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    rows = conn.execute(
        "SELECT ts_utc, tvl FROM chain_tvl WHERE chain=? ORDER BY ts_utc",
        (chain,),
    ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def tvl_features(symbol: str) -> pd.DataFrame:
    chain = "Ethereum" if symbol == "ETHUSDT" else "Solana"
    tvl = load_tvl(chain)
    base = load_base(symbol)
    if tvl.empty:
        return pd.DataFrame(index=base.index)
    tvl7 = tvl / tvl.shift(7) - 1
    tvl30 = tvl / tvl.shift(30) - 1
    mean30 = tvl.rolling(30).mean()
    std30 = tvl.rolling(30).std()
    z30 = (tvl - mean30) / std30.replace(0, np.nan)
    accel7 = tvl7 - tvl7.shift(7)
    out = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        row = {
            "tvl_level": float(tvl.asof(cutoff)) if pd.notna(tvl.asof(cutoff)) else np.nan,
            "tvl_chg7": float(tvl7.asof(cutoff)) if pd.notna(tvl7.asof(cutoff)) else np.nan,
            "tvl_chg30": float(tvl30.asof(cutoff)) if pd.notna(tvl30.asof(cutoff)) else np.nan,
            "tvl_z30": float(z30.asof(cutoff)) if pd.notna(z30.asof(cutoff)) else np.nan,
            "tvl_accel7": float(accel7.asof(cutoff)) if pd.notna(accel7.asof(cutoff)) else np.nan,
        }
        out.append(row)
    return pd.DataFrame(out, index=base.index)


def main() -> None:
    t0 = time.time()
    btc_base = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc_base)
        df["profit"] = (df["ret"] > 0).astype(int)
        tf = tvl_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), tf], axis=1)
        base_feats = FEATURES + FUND_ALL
        new_feats = base_feats + list(tf.columns)
        print(f"\n=== {sym} TVL ===")
        for label in ("calm", "profit"):
            b = auc_for(df, base_feats, label)
            n = auc_for(df, new_feats, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"tvl AUC={n['auc']:.3f} top20={n['top20']:.0f}%"
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
