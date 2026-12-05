"""Causal DEX-volume feature test for ETH/SOL.

The DexPaprika daily series starts around 2025-08-15.  We therefore restrict
the evaluation to sessions after the 30-day rolling features are available and
use a strict chronological split: train on the remaining 2025 sessions, test
on 2026 sessions.  Base and base+DEX models are evaluated on the same test set.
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
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_dex_volume(network: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT ts_utc, volume_usd FROM dex_volume WHERE network=? ORDER BY ts_utc",
        (network,),
    ).fetchall()
    conn.close()
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def dex_features(symbol: str) -> pd.DataFrame:
    network = "ethereum" if symbol == "ETHUSDT" else "solana"
    vol = load_dex_volume(network)
    base = load_base(symbol)
    if vol.empty:
        return pd.DataFrame(index=base.index)

    logv = np.log1p(vol)
    chg7 = vol / vol.shift(7) - 1
    chg30 = vol / vol.shift(30) - 1
    mean30 = vol.rolling(30).mean()
    std30 = vol.rolling(30).std()
    z30 = (vol - mean30) / std30.replace(0, np.nan)
    accel7 = chg7 - chg7.shift(7)
    log_chg7 = logv - logv.shift(7)

    rows = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)

        def val(s):
            try:
                v = s.asof(cutoff)
            except Exception:
                v = np.nan
            return float(v) if pd.notna(v) else np.nan

        rows.append(
            {
                "dex_vol_log": val(logv),
                "dex_vol_chg7": val(chg7),
                "dex_vol_chg30": val(chg30),
                "dex_vol_z30": val(z30),
                "dex_vol_accel7": val(accel7),
                "dex_vol_log_chg7": val(log_chg7),
            }
        )
    return pd.DataFrame(rows, index=base.index)


def restricted_auc(df: pd.DataFrame, feats: list[str], label: str) -> dict:
    train = df[df["year"] == 2025]
    test = df[df["year"] == 2026]
    if len(train) < 15 or len(test) < 15:
        return {"auc": np.nan, "top20": np.nan, "base": np.nan, "n": 0}
    keep = list(dict.fromkeys(c for c in feats if train[c].nunique() > 1))
    med = train[keep].median()
    Xtr = train[keep].fillna(med)
    Xte = test[keep].fillna(med)
    mdl = HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=8,
        random_state=0,
    )
    mdl.fit(Xtr, train[label])
    p = mdl.predict_proba(Xte)[:, 1]
    y = test[label].to_numpy()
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
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        d = dex_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), d], axis=1)

        # Keep sessions where the slowest feature is causal and available.
        dex_cols = list(d.columns)
        avail = df[dex_cols].notna().all(axis=1)
        usable = df[avail & (df["start"].dt.tz_convert("UTC") >= pd.Timestamp("2025-09-16", tz="UTC"))].copy()
        if usable.empty:
            print(f"\n=== {sym}: no usable DEX sessions ===")
            continue

        base_feats = FEATURES + FUND_ALL
        new_feats = base_feats + dex_cols
        print(f"\n=== {sym} DEX volume (train=2025, test=2026) ===", flush=True)
        print(f"usable sessions: train={(usable['year']==2025).sum()} test={(usable['year']==2026).sum()}")
        for label in ("calm", "profit"):
            b = restricted_auc(usable, base_feats, label)
            n = restricted_auc(usable, new_feats, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% "
                f"| +dex AUC={n['auc']:.3f} top20={n['top20']:.0f}% "
                f"(base rate={b['base']:.0f}%, n={b['n']})",
                flush=True,
            )

        # Univariate causal check for each DEX feature on the same test set.
        print("  univariate test-year AUC:")
        for c in dex_cols:
            a = restricted_auc(usable, [c], "profit")
            b = restricted_auc(usable, [c], "calm")
            print(
                f"    {c:18s} profit={a['auc']:.3f} calm={b['auc']:.3f}"
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
