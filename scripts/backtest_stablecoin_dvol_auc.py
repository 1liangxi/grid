"""AUC gate for stablecoin exchange flow/reserve + Deribit DVOL.

Stablecoin history starts 2022-12, so the out-of-sample gate uses 2024-2026
while training on all earlier sessions.  This avoids evaluating 2023 when the
feature is mostly missing.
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
from backtest_calm_ml_funding import FUND_FEATURES  # noqa: E402
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_new_features_auc import auc_for  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
BASE_FEATURES = FEATURES + FUND_ALL
TEST_YEARS = (2024, 2025, 2026)


def load_stablecoin(metric: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT ts_utc, value FROM stablecoin_flow WHERE metric=? ORDER BY ts_utc",
        (metric,),
    ).fetchall()
    conn.close()
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def stablecoin_features(base: pd.DataFrame) -> pd.DataFrame:
    net = load_stablecoin("netflow")
    res = load_stablecoin("reserve")
    if net.empty:
        return pd.DataFrame(index=base.index)
    net7_mean = net.rolling(7, min_periods=3).mean()
    net30_mean = net.rolling(30, min_periods=7).mean()
    net7_cum = net.rolling(7, min_periods=3).sum()
    net30_cum = net.rolling(30, min_periods=7).sum()
    net_std30 = net.rolling(30, min_periods=7).std()
    net_z30 = (net - net30_mean) / net_std30.replace(0, np.nan)
    res7_chg = res.pct_change(7)
    res30_chg = res.pct_change(30)
    res30_mean = res.rolling(30, min_periods=7).mean()
    res30_std = res.rolling(30, min_periods=7).std()
    res_z30 = (res - res30_mean) / res30_std.replace(0, np.nan)
    net_res_ratio = net / res.replace(0, np.nan)
    series = {
        "sc_netflow": net,
        "sc_net7_mean": net7_mean,
        "sc_net30_mean": net30_mean,
        "sc_net7_cum": net7_cum,
        "sc_net30_cum": net30_cum,
        "sc_net_z30": net_z30,
        "sc_reserve": res,
        "sc_res7_chg": res7_chg,
        "sc_res30_chg": res30_chg,
        "sc_res_z30": res_z30,
        "sc_net_res_ratio": net_res_ratio,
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


def auc_for_years(df: pd.DataFrame, feats: list[str], label: str) -> dict:
    p = np.full(len(df), np.nan)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = [c for c in feats if tr[c].nunique() > 1]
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
    ok = np.isfinite(p) & np.isfinite(y)
    auc = roc_auc_score(y[ok], p[ok])
    k = max(1, int(ok.sum() * 0.20))
    idx = np.argsort(p[ok])[-k:]
    return {
        "auc": auc,
        "top20": float(y[ok][idx].mean() * 100),
        "base": float(y[ok].mean() * 100),
        "n": int(ok.sum()),
    }


def single_auc(df: pd.DataFrame, cols: list[str], label: str) -> pd.DataFrame:
    blind = df["year"].isin(TEST_YEARS).to_numpy()
    y = df[label].to_numpy()[blind]
    rows = []
    for c in cols:
        v = df[c].to_numpy()[blind]
        ok = np.isfinite(v)
        if ok.sum() < 30 or np.nanstd(v[ok]) == 0:
            rows.append((c, np.nan, np.nan, np.nan))
            continue
        yf, vf = y[ok], v[ok]
        corr = np.corrcoef(vf, yf)[0, 1]
        score = vf if corr >= 0 else -vf
        auc = roc_auc_score(yf, score)
        auc = max(auc, 1.0 - auc)
        k = max(1, int(len(vf) * 0.20))
        top20 = float(yf[np.argsort(score)[-k:]].mean() * 100)
        rows.append((c, auc, top20, float(yf.mean() * 100)))
    return pd.DataFrame(rows, columns=["feature", "auc", "top20", "base"]).sort_values(
        "auc", ascending=False
    )


def main() -> None:
    t0 = time.time()
    btc = None
    for sym in ("SOLUSDT", "ETHUSDT"):
        if btc is None:
            btc = prepare("BTCUSDT", btc)
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        sc = stablecoin_features(df)
        dv = dvol_features(sym).reset_index(drop=True)
        df = pd.concat([df.reset_index(drop=True), sc.reset_index(drop=True), dv], axis=1)
        new_cols = list(sc.columns) + list(dv.columns)
        print(f"\n=== {sym} ===", flush=True)
        for label in ("calm", "profit"):
            b = auc_for_years(df, BASE_FEATURES, label)
            n = auc_for_years(df, BASE_FEATURES + new_cols, label)
            print(
                f"  {label:6s}: base AUC={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"+stablecoin/dvol AUC={n['auc']:.3f} top20={n['top20']:.0f}%",
                flush=True,
            )
        for label in ("calm", "profit"):
            s = single_auc(df, new_cols, label)
            print(f"  top single {label}:", flush=True)
            print(s.head(8).to_string(index=False), flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
