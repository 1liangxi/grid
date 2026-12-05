"""Combined chain activity features: DEX volume, TVL, fees, turnover."""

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


def load_series(table: str, value_col: str, chain: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        f"SELECT ts_utc, {value_col} FROM {table} WHERE chain=? ORDER BY ts_utc",
        (chain,),
    ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def make_series_features(s: pd.Series, prefix: str) -> pd.DataFrame:
    out = pd.DataFrame(index=s.index)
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
    out[f"{prefix}_log"] = logv
    out[f"{prefix}_chg1"] = chg1
    out[f"{prefix}_chg7"] = chg7
    out[f"{prefix}_chg30"] = chg30
    out[f"{prefix}_z30"] = z30
    out[f"{prefix}_accel7"] = accel7
    out[f"{prefix}_accel30"] = accel30
    out[f"{prefix}_log_chg7"] = log_chg7
    return out


def align_asof(s: pd.Series, starts: pd.Series) -> np.ndarray:
    return np.asarray(
        [
            float(s.asof(x.tz_convert("UTC") - pd.Timedelta(hours=1)))
            if len(s) and pd.notna(s.asof(x.tz_convert("UTC") - pd.Timedelta(hours=1)))
            else np.nan
            for x in starts
        ]
    )


def activity_features(symbol: str, btc: pd.DataFrame) -> pd.DataFrame:
    chain = "Ethereum" if symbol == "ETHUSDT" else "Solana"
    vol = load_series("chain_dex_volume", "volume_usd", chain)
    tvl = load_series("chain_tvl", "tvl", chain)
    fees = load_series("chain_fees", "fees_usd", chain)
    df = prepare(symbol, btc)
    starts = df["start"]
    feats = pd.DataFrame(index=df.index)
    turnover = vol / tvl.replace(0, np.nan)
    for raw, prefix in ((vol, "vol"), (tvl, "tvl"), (fees, "fee"), (turnover, "turn")):
        for c, s in make_series_features(raw, prefix).items():
            feats[c] = align_asof(s, starts)
    return feats


def main() -> None:
    t0 = time.time()
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    base_feats = FEATURES + FUND_ALL
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        af = activity_features(sym, btc).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), af], axis=1)
        new_feats = base_feats + list(af.columns)
        print(f"\n=== {sym} combined chain activity ===", flush=True)
        for label in ("calm", "profit"):
            b = auc_for(df, base_feats, label)
            n = auc_for(df, new_feats, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"+all AUC={n['auc']:.3f} top20={n['top20']:.0f}% "
                f"(base={b['base']:.0f}%, n={b['n']})",
                flush=True,
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
