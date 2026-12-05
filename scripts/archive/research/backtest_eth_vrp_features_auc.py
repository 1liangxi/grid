"""ETH volatility risk premium (DVOL - realized vol) as a causal feature.

Mechanism gate: implied vol is a market price for future volatility, while
realized vol is backward-looking.  The gap between them should, in theory,
contain forward-looking information that raw price/volume/fees do not.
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
from backtest_new_features_auc import auc_for, load_1h  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_dvol(currency: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT ts_utc, close FROM dvol WHERE currency=? ORDER BY ts_utc",
        (currency,),
    ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def realized_vol_30d(h: pd.DataFrame) -> pd.Series:
    ret = np.log(h["close"] / h["close"].shift(1))
    rv = ret.rolling(30 * 24, min_periods=20 * 24).std() * np.sqrt(365 * 24)
    return rv


def vrp_features(symbol: str) -> pd.DataFrame:
    base = load_base(symbol)
    dvol = load_dvol("ETH")
    h = load_1h(symbol)
    rv = realized_vol_30d(h)
    vrp = dvol - rv
    mean90 = vrp.rolling(90 * 24, min_periods=30 * 24).mean()
    std90 = vrp.rolling(90 * 24, min_periods=30 * 24).std()
    z90 = (vrp - mean90) / std90.replace(0, np.nan)
    chg7 = vrp - vrp.shift(7 * 24)
    chg30 = vrp - vrp.shift(30 * 24)
    series = {
        "vrp_level": vrp,
        "vrp_z90": z90,
        "vrp_chg7": chg7,
        "vrp_chg30": chg30,
        "dvol_level": dvol,
        "rv30_level": rv,
    }
    rows = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        row = {}
        for name, s in series.items():
            v = s.asof(cutoff)
            row[name] = float(v) if pd.notna(v) else np.nan
        rows.append(row)
    return pd.DataFrame(rows, index=base.index)


def main() -> None:
    t0 = time.time()
    sym = "ETHUSDT"
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    df = prepare(sym, btc)
    df["profit"] = (df["ret"] > 0).astype(int)
    vf = vrp_features(sym).reset_index(drop=True)
    df = pd.concat([df.reset_index(drop=True), vf], axis=1)
    base_feats = FEATURES + FUND_ALL
    vrp_feats = [c for c in vf.columns if c != "dvol_level" and c != "rv30_level"]
    new_feats = base_feats + vrp_feats
    print("=== ETH VRP ===", flush=True)
    for label in ("calm", "profit"):
        b = auc_for(df, base_feats, label)
        n = auc_for(df, new_feats, label)
        print(
            f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
            f"+vrp AUC={n['auc']:.3f} top20={n['top20']:.0f}%"
        )
    for c in vf.columns:
        r = auc_for(df, [c], "calm")
        p = auc_for(df, [c], "profit")
        print(f"    {c:12s} calm={r['auc']:.3f} profit={p['auc']:.3f}")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
