# --- LOAD-BEARING despite the name ------------------------------
# Imported at MODULE IMPORT TIME by `live_trading/sol_model.py`.
# Removing, renaming or moving this file breaks the live engine, not just
# a research script: the import sits at the top of the importing module,
# unconditionally, after `scripts/` is added to `sys.path`. The name says
# 'backtest' because that is how it started, not because that is all it is.
#
# Declared in `scripts/check_doc_truth.py` (LIVE_SURFACE_IMPORTS and
# DYNAMIC_REQUIREMENTS); a new cross-boundary import fails CI.
# --------------------------------------------------------------
"""Test ETH Deribit DVOL as a causal feature for ETH calm/profit."""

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


def dvol_features(symbol: str) -> pd.DataFrame:
    eth = load_dvol("ETH")
    btc = load_dvol("BTC")
    base = load_base(symbol)
    if eth.empty:
        return pd.DataFrame(index=base.index)
    spread = eth - btc
    ratio = eth / btc.replace(0, np.nan)
    mean30 = eth.rolling(30).mean()
    std30 = eth.rolling(30).std()
    z30 = (eth - mean30) / std30.replace(0, np.nan)
    chg7 = eth / eth.shift(7) - 1
    series = {
        "dvol_level": eth,
        "dvol_chg7": chg7,
        "dvol_z30": z30,
        "dvol_spread": spread,
        "dvol_ratio": ratio,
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
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    sym = "ETHUSDT"
    df = prepare(sym, btc)
    df["profit"] = (df["ret"] > 0).astype(int)
    ff = dvol_features(sym).reset_index(drop=True)
    df = pd.concat([df.reset_index(drop=True), ff], axis=1)
    base_feats = FEATURES + FUND_ALL
    new_feats = base_feats + list(ff.columns)
    print("=== ETH DVOL ===", flush=True)
    for label in ("calm", "profit"):
        b = auc_for(df, base_feats, label)
        n = auc_for(df, new_feats, label)
        print(
            f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
            f"+dvol AUC={n['auc']:.3f} top20={n['top20']:.0f}%"
        )
    for c in ff.columns:
        r = auc_for(df, [c], "calm")
        p = auc_for(df, [c], "profit")
        print(f"    {c:12s} calm={r['auc']:.3f} profit={p['auc']:.3f}")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
