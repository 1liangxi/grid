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
"""Causal Binance taker buy/sell imbalance features for 3d grid sessions.

Data:
  data/market.db -> binance_futures_klines (USDT-margined 1h)

Features are all evaluated at the last completed 1h bar before each session
start.  The test protocol is the same as the existing identifiability suite:
walk-forward out-of-sample 2023-2026, train 2020 through the prior year.

Usage:
  python scripts/backtest_taker_features_auc.py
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

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
BASE_FEATURES = FEATURES + FUND_ALL
THRESHOLDS = (0.5, 0.6, 0.7)
WINDOWS = (6, 24, 72)


def load_taker_hourly(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB)
    df = pd.read_sql_query(
        """
        SELECT open_time, open, high, low, close, volume,
               quote_volume, count, taker_buy_volume, taker_buy_quote_volume
        FROM binance_futures_klines
        WHERE symbol=?
        ORDER BY open_time
        """,
        conn,
        params=(symbol,),
    )
    conn.close()
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    df = df.set_index("ts").sort_index()
    df["sell_volume"] = (df["volume"] - df["taker_buy_volume"]).clip(lower=0.0)
    df["buy_volume"] = df["taker_buy_volume"]
    df["taker_ratio"] = np.where(
        df["volume"] > 0,
        df["taker_buy_volume"] / df["volume"],
        0.5,
    )
    df["quote_ratio"] = np.where(
        df["quote_volume"] > 0,
        df["taker_buy_quote_volume"] / df["quote_volume"],
        0.5,
    )
    df["imbalance"] = 2.0 * df["taker_ratio"] - 1.0
    df["net_delta"] = df["buy_volume"] - df["sell_volume"]
    df["log_volume"] = np.log1p(df["volume"])
    return df


def add_rolling_taker_features(h: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=h.index)
    vol = h["volume"].replace(0, np.nan)
    buy = h["buy_volume"]
    sell = h["sell_volume"]
    imb = h["imbalance"]
    ratio = h["taker_ratio"]

    for w in WINDOWS:
        out[f"imb{w}_mean"] = imb.rolling(w, min_periods=max(3, w // 4)).mean()
        out[f"imb{w}_std"] = imb.rolling(w, min_periods=max(3, w // 4)).std()
        out[f"ratio{w}_mean"] = ratio.rolling(w, min_periods=max(3, w // 4)).mean()
        out[f"ratio{w}_std"] = ratio.rolling(w, min_periods=max(3, w // 4)).std()
        out[f"net_delta{w}_share"] = (
            buy.rolling(w, min_periods=max(3, w // 4)).sum()
            - sell.rolling(w, min_periods=max(3, w // 4)).sum()
        ) / vol.rolling(w, min_periods=max(3, w // 4)).sum().replace(0, np.nan)
        out[f"vol{w}_sum"] = vol.rolling(w, min_periods=max(3, w // 4)).sum()
        out[f"buy_share{w}"] = (
            buy.rolling(w, min_periods=max(3, w // 4)).sum()
            / vol.rolling(w, min_periods=max(3, w // 4)).sum().replace(0, np.nan)
        )

    # Trends and acceleration relative to the same horizon.
    out["imb24_trend"] = out["imb24_mean"] - out["imb24_mean"].shift(24)
    out["imb6_trend"] = out["imb6_mean"] - out["imb6_mean"].shift(6)
    out["ratio24_trend"] = out["ratio24_mean"] - out["ratio24_mean"].shift(24)
    out["imb6_accel"] = out["imb6_trend"] - out["imb6_trend"].shift(6)

    # Longer baseline for normalization.
    ratio168_mean = ratio.rolling(168, min_periods=24).mean()
    ratio168_std = ratio.rolling(168, min_periods=24).std().replace(0, np.nan)
    out["ratio24_z168"] = (out["ratio24_mean"] - ratio168_mean) / ratio168_std
    vol168_mean = vol.rolling(168, min_periods=24).mean().replace(0, np.nan)
    out["vol24_z168"] = out["vol24_sum"] / 24.0 / vol168_mean

    # Share of last 24h with unusually strong buy/sell imbalance.
    out["imb_abs24"] = imb.abs().rolling(24, min_periods=6).mean()
    out["imb_extreme24"] = (
        (imb.abs() > imb.abs().rolling(168, min_periods=24).quantile(0.75))
        .astype(float)
        .rolling(24, min_periods=6)
        .mean()
    )
    return out


def build_taker_features(symbol: str, base: pd.DataFrame) -> pd.DataFrame:
    h = load_taker_hourly(symbol)
    if h.empty:
        return pd.DataFrame(index=base.index)
    f = add_rolling_taker_features(h)
    rows = []
    for start in base["start"]:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        rows.append(f.asof(cutoff).to_dict())
    out = pd.DataFrame(rows, index=base.index)
    return out


def single_feature_auc(df: pd.DataFrame, cols: list[str], label: str) -> pd.DataFrame:
    rows = []
    blind = df["year"].isin(TEST_YEARS).to_numpy()
    y = df[label].to_numpy()[blind]
    for c in cols:
        v = df[c].to_numpy()
        vb = v[blind]
        if np.isnan(vb).all() or np.nanstd(vb) == 0:
            rows.append((c, np.nan, np.nan, np.nan))
            continue
        finite = np.isfinite(vb)
        if finite.sum() < 30:
            rows.append((c, np.nan, np.nan, np.nan))
            continue
        yf, vf = y[finite], vb[finite]
        # Orient the score so positive values correspond to the label.
        corr = np.corrcoef(vf, yf)[0, 1]
        score = vf if corr >= 0 else -vf
        auc = roc_auc_score(yf, score)
        auc = max(auc, 1.0 - auc)
        k = max(1, int(len(vf) * 0.20))
        idx = np.argsort(score)[-k:]
        top20 = float(yf[idx].mean() * 100)
        rows.append((c, auc, top20, float(yf.mean() * 100)))
    return pd.DataFrame(rows, columns=["feature", "auc", "top20", "base"]).sort_values(
        "auc", ascending=False
    )


def oos_auc(df: pd.DataFrame, feats: list[str], label: str) -> dict:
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


def walk_forward_returns(df: pd.DataFrame, feats: list[str]) -> dict:
    sel_dep = np.zeros(len(df), dtype=bool)
    sel_prec = []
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
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = None, -10**9
        for thr in THRESHOLDS:
            trp = mdl.predict_proba(Xtr)[:, 1]
            trdep = overlay(tr, trp >= thr)
            c = period_cum(tr, trdep, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        deploy = p >= best_thr
        idx = te.index[deploy]
        sel_dep[idx] = True
        sel_prec.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
    dep = overlay(df, sel_dep)
    return {
        "cum": period_cum(df, dep, TEST_YEARS),
        "n": int(dep.sum()),
        "prec": round(float(np.nanmean(sel_prec)) * 100, 1) if sel_prec else None,
    }


def main() -> None:
    t0 = time.time()
    btc_base = None
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        if btc_base is None:
            btc_base = prepare("BTCUSDT", load_base("BTCUSDT"))
        df = prepare(sym, btc_base)
        df["profit"] = (df["ret"] > 0).astype(int)
        tf = build_taker_features(sym, df)
        df = pd.concat([df, tf], axis=1)
        taker_cols = list(tf.columns)
        print(f"\n=== {sym} ===", flush=True)
        for label in ("calm", "profit"):
            base = oos_auc(df, BASE_FEATURES, label)
            full = oos_auc(df, BASE_FEATURES + taker_cols, label)
            print(
                f"  {label:6s}: base AUC={base['auc']:.3f} top20={base['top20']:.0f}% | "
                f"base+taker AUC={full['auc']:.3f} top20={full['top20']:.0f}%",
                flush=True,
            )
        s = single_feature_auc(df, taker_cols, "calm")
        print("  top single taker features for calm:", flush=True)
        print(s.head(8).to_string(index=False), flush=True)
        s = single_feature_auc(df, taker_cols, "profit")
        print("  top single taker features for profit:", flush=True)
        print(s.head(8).to_string(index=False), flush=True)
        b = walk_forward_returns(df, BASE_FEATURES)
        f = walk_forward_returns(df, BASE_FEATURES + taker_cols)
        print(
            f"  actual walk-forward: base={b['cum']:+.2f}% ({b['n']} deploy, "
            f"P(calm)={b['prec']}%) | base+taker={f['cum']:+.2f}% "
            f"({f['n']} deploy, P(calm)={f['prec']}%)",
            flush=True,
        )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
