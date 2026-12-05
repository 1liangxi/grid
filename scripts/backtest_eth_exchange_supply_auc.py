"""ETH exchange supply (SplyExNtv) features: AUC gate."""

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
from backtest_calm_ml_funding import FUND_FEATURES  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
BASE_FEATURES = FEATURES + FUND_ALL
TEST_YEARS = (2023, 2024, 2025, 2026)


def load_supply() -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT ts_utc, native_units FROM eth_exchange_supply ORDER BY ts_utc"
    ).fetchall()
    conn.close()
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def supply_features(base: pd.DataFrame) -> pd.DataFrame:
    sup = load_supply()
    if sup.empty:
        return pd.DataFrame(index=base.index)
    # Exchange supply decrease = coins leaving exchanges = often bullish/accumulation.
    flow = -sup.diff()
    flow7 = -sup.diff(7)
    flow30 = -sup.diff(30)
    flow7_mean = flow.rolling(7, min_periods=3).mean()
    flow30_mean = flow.rolling(30, min_periods=7).mean()
    sup30_mean = sup.rolling(30, min_periods=7).mean()
    sup30_std = sup.rolling(30, min_periods=7).std()
    sup_z30 = (sup - sup30_mean) / sup30_std.replace(0, np.nan)
    series = {
        "eth_ex_supply": sup,
        "eth_ex_flow": flow,
        "eth_ex_flow7": flow7,
        "eth_ex_flow30": flow30,
        "eth_ex_flow7_mean": flow7_mean,
        "eth_ex_flow30_mean": flow30_mean,
        "eth_ex_supply_z30": sup_z30,
    }
    rows = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC").normalize() - pd.Timedelta(days=1)
        row = {}
        for name, s in series.items():
            v = s.asof(cutoff)
            row[name] = float(v) if pd.notna(v) else np.nan
        rows.append(row)
    return pd.DataFrame(rows, index=base.index)


def auc_for(df, feats, label):
    p = np.full(len(df), np.nan)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = [c for c in feats if tr[c].nunique() > 1]
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr[label])
        p[np.flatnonzero((df["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]
    blind = df["year"].isin(TEST_YEARS).to_numpy()
    p, y = p[blind], df[label].to_numpy()[blind]
    ok = np.isfinite(p) & np.isfinite(y)
    auc = roc_auc_score(y[ok], p[ok])
    k = max(1, int(ok.sum() * 0.20))
    top20 = float(y[ok][np.argsort(p[ok])[-k:]].mean() * 100)
    return auc, top20, float(y[ok].mean() * 100)


def main() -> None:
    t0 = time.time()
    btc = prepare("BTCUSDT", None)
    df = prepare("ETHUSDT", btc)
    df["profit"] = (df["ret"] > 0).astype(int)
    sf = supply_features(df).reset_index(drop=True)
    df = pd.concat([df.reset_index(drop=True), sf], axis=1)
    new_cols = list(sf.columns)
    print("=== ETH exchange supply features ===", flush=True)
    for label in ("calm", "profit"):
        b = auc_for(df, BASE_FEATURES, label)
        n = auc_for(df, BASE_FEATURES + new_cols, label)
        print(
            f"  {label:6s}: base AUC={b[0]:.3f} top20={b[1]:.0f}% | "
            f"+supply AUC={n[0]:.3f} top20={n[1]:.0f}%",
            flush=True,
        )
    for c in new_cols:
        a1 = auc_for(df, [c], "calm")
        a2 = auc_for(df, [c], "profit")
        print(f"  {c:20s} calm={a1[0]:.3f} profit={a2[0]:.3f}", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
