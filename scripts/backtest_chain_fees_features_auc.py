"""Test DefiLlama chain-level fee features for ETH/SOL."""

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

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_fees(chain: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT ts_utc, fees_usd FROM chain_fees WHERE chain=? ORDER BY ts_utc",
        (chain,),
    ).fetchall()
    conn.close()
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def fee_features(symbol: str) -> pd.DataFrame:
    chain = "Ethereum" if symbol == "ETHUSDT" else "Solana"
    s = load_fees(chain)
    base = load_base(symbol)
    if s.empty:
        return pd.DataFrame(index=base.index)
    logv = np.log1p(s)
    chg1 = s / s.shift(1) - 1
    chg7 = s / s.shift(7) - 1
    chg30 = s / s.shift(30) - 1
    mean30 = s.rolling(30).mean()
    std30 = s.rolling(30).std()
    z30 = (s - mean30) / std30.replace(0, np.nan)
    accel7 = chg7 - chg7.shift(7)
    accel30 = chg30 - chg30.shift(30)
    log_chg7 = logv - logv.shift(7)
    series = {
        "fee_log": logv,
        "fee_chg1": chg1,
        "fee_chg7": chg7,
        "fee_chg30": chg30,
        "fee_z30": z30,
        "fee_accel7": accel7,
        "fee_accel30": accel30,
        "fee_log_chg7": log_chg7,
    }
    rows = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        row = {}
        for name, series_item in series.items():
            v = series_item.asof(cutoff)
            row[name] = float(v) if pd.notna(v) else np.nan
        rows.append(row)
    return pd.DataFrame(rows, index=base.index)


def main() -> None:
    t0 = time.time()
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    base_feats = FEATURES + FUND_ALL
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        ff = fee_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), ff], axis=1)
        new_feats = base_feats + list(ff.columns)
        print(f"\n=== {sym} chain fees ===", flush=True)
        for label in ("calm", "profit"):
            b = auc_for(df, base_feats, label)
            n = auc_for(df, new_feats, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"+fees AUC={n['auc']:.3f} top20={n['top20']:.0f}%"
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
