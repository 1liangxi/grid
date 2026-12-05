"""Full-history DefiLlama chain DEX-volume feature test for ETH/SOL.

Uses the same strict walk-forward scheme as the existing AUC diagnostics:
train on all sessions before the test year, predict that year.
"""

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


def load_chain_dex_volume(chain: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT ts_utc, volume_usd FROM chain_dex_volume WHERE chain=? ORDER BY ts_utc",
        (chain,),
    ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def dex_features(symbol: str) -> pd.DataFrame:
    chain = "Ethereum" if symbol == "ETHUSDT" else "Solana"
    vol = load_chain_dex_volume(chain)
    base = load_base(symbol)
    if vol.empty:
        return pd.DataFrame(index=base.index)

    logv = np.log1p(vol)
    chg1 = vol / vol.shift(1) - 1
    chg7 = vol / vol.shift(7) - 1
    chg30 = vol / vol.shift(30) - 1
    mean30 = vol.rolling(30).mean()
    std30 = vol.rolling(30).std()
    z30 = (vol - mean30) / std30.replace(0, np.nan)
    accel7 = chg7 - chg7.shift(7)
    accel30 = chg30 - chg30.shift(30)
    log_chg7 = logv - logv.shift(7)

    series = {
        "dex_vol_log": logv,
        "dex_vol_chg1": chg1,
        "dex_vol_chg7": chg7,
        "dex_vol_chg30": chg30,
        "dex_vol_z30": z30,
        "dex_vol_accel7": accel7,
        "dex_vol_accel30": accel30,
        "dex_vol_log_chg7": log_chg7,
    }

    rows = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        row = {}
        for name, s in series.items():
            try:
                v = s.asof(cutoff)
            except Exception:
                v = np.nan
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
        d = dex_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), d], axis=1)
        new_feats = base_feats + list(d.columns)
        print(f"\n=== {sym} chain DEX volume ===", flush=True)
        for label in ("calm", "profit"):
            b = auc_for(df, base_feats, label)
            n = auc_for(df, new_feats, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"+dex AUC={n['auc']:.3f} top20={n['top20']:.0f}% "
                f"(base={b['base']:.0f}%, n={b['n']})",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
