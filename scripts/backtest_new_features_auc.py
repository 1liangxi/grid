"""AUC test for lead-lag, intraday volatility, cross-coin strength and gas.

Builds causal hourly features at each 3d session start from existing 1m data,
then compares sample-out AUC for calm and profit labels against the baseline
price+funding feature set.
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

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_eth_gas import gas_features  # noqa: E402
from backtest_identifiability_auc import load_base, prepare  # noqa: E402

CACHE = os.path.join(ROOT, "output", "dataset_cache")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_1h(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn,
        params=(symbol,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    h = df.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    h["ret"] = np.log(h["close"] / h["close"].shift(1))
    return h


def build_hourly_features(symbol: str, btc_h: pd.DataFrame) -> pd.DataFrame:
    h = load_1h(symbol)
    close = h["close"]
    ret = h["ret"]
    feats = pd.DataFrame(index=h.index)
    feats["ret24"] = close / close.shift(24) - 1
    feats["ret72"] = close / close.shift(72) - 1
    feats["rv24"] = ret.rolling(24).std() * np.sqrt(24)
    feats["rv72"] = ret.rolling(72).std() * np.sqrt(72)
    feats["hl24"] = h["high"].rolling(24).max() / h["low"].rolling(24).min() - 1
    feats["hl72"] = h["high"].rolling(72).max() / h["low"].rolling(72).min() - 1

    btc_ret = btc_h["ret"]
    btc_close = btc_h["close"]
    feats["btc_ret24"] = btc_close / btc_close.shift(24) - 1
    feats["btc_ret72"] = btc_close / btc_close.shift(72) - 1
    feats["btc_rv24"] = btc_ret.rolling(24).std() * np.sqrt(24)
    feats["btc_rv72"] = btc_ret.rolling(72).std() * np.sqrt(72)
    feats["rel_ret24"] = feats["ret24"] - feats["btc_ret24"]
    feats["rel_ret72"] = feats["ret72"] - feats["btc_ret72"]
    feats["rel_rv24"] = feats["rv24"] / feats["btc_rv24"].replace(0, np.nan)
    feats["rel_rv72"] = feats["rv72"] / feats["btc_rv72"].replace(0, np.nan)
    feats["corr_lag1_72"] = ret.rolling(72).corr(btc_ret.shift(1))

    base = load_base(symbol)
    out = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        row = {}
        for c in feats.columns:
            v = feats[c].asof(cutoff)
            row[c] = float(v) if pd.notna(v) else np.nan
        out.append(row)
    return pd.DataFrame(out, index=base.index)


def auc_for(df: pd.DataFrame, feats: list[str], label: str) -> dict:
    p = np.full(len(df), np.nan)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=20,
            random_state=0,
        )
        mdl.fit(Xtr, tr[label])
        p[np.flatnonzero((df["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]
    blind = df["year"].isin(TEST_YEARS).to_numpy()
    p, y = p[blind], df[label].to_numpy()[blind]
    auc = roc_auc_score(y, p)
    k = max(1, int(len(p) * 0.20))
    idx = np.argsort(p)[-k:]
    return {
        "auc": auc,
        "top20": float(y[idx].mean() * 100),
        "base": float(y.mean() * 100),
        "n": len(p),
    }


def main() -> None:
    t0 = time.time()
    btc_base = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    btc_h = load_1h("BTCUSDT")
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc_base)
        df["profit"] = (df["ret"] > 0).astype(int)
        hf = build_hourly_features(sym, btc_h)
        hf = hf.reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), hf], axis=1)
        if sym == "ETHUSDT":
            gf = gas_features(df)
            df = pd.concat([df, gf], axis=1)
        new_cols = list(hf.columns)
        gas_cols = ["gas_now", "gas_7d", "gas_trend", "gas_std7"] if sym == "ETHUSDT" else []
        base_feats = FEATURES + FUND_ALL
        new_feats = base_feats + new_cols + gas_cols
        print(f"\n=== {sym} ===")
        for label in ("calm", "profit"):
            b = auc_for(df, base_feats, label)
            n = auc_for(df, new_feats, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"new AUC={n['auc']:.3f} top20={n['top20']:.0f}%"
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
