# --- LOAD-BEARING despite the name ------------------------------
# Imported at MODULE IMPORT TIME by `live_trading/signals.py`, `live_trading/sol_model.py`.
# Removing, renaming or moving this file breaks the live engine, not just
# a research script: the import sits at the top of the importing module,
# unconditionally, after `scripts/` is added to `sys.path`. The name says
# 'backtest' because that is how it started, not because that is all it is.
#
# Declared in `scripts/check_doc_truth.py` (LIVE_SURFACE_IMPORTS and
# DYNAMIC_REQUIREMENTS); a new cross-boundary import fails CI.
# --------------------------------------------------------------
"""ML calm classifier: predict "next 3-day session is calm" (per-coin adaptive),
walk-forward validated, then deploy the grid on high-confidence sessions.

Label: calm = (session range <= coin's own median) & (session ER <= median).
Features (causal, at session start, pre-registered ~18): rng72, ATR/close,
ER3/5/10, rng5/10, prior-1/2 session rng & er, daily ADX, price position,
5/10-day returns, 20-day vol, and (for ETH/SOL) BTC's rng72 & ER5 at start.

Model: HistGradientBoostingClassifier (fixed params, no tuning).
Walk-forward: train on all sessions BEFORE test year, predict that year.
Thresholds {0.5, 0.6, 0.7} pre-registered; threshold selected on training by
grid return, blind-tested on the year. Overlay = cooldown 1 + 5% distance.

Usage:
  python scripts/backtest_calm_ml.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
DB = os.path.join(ROOT, "data", "market.db")

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

CAP = 10_000.0
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
GRID_START = pd.Timestamp("2020-09-20 00:00", tz="Asia/Shanghai")
THRESHOLDS = (0.5, 0.6, 0.7)
TEST_YEARS = (2023, 2024, 2025, 2026)
FEATURES = [
    "rng72", "atr_c", "er3", "er5", "er10", "rng5", "rng10",
    "p1_rng", "p1_er", "p2_rng", "p2_er", "adx", "pos10",
    "ret5", "ret10", "vol20", "btc_rng72", "btc_er5",
]


def load_1m(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB)
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn, params=(symbol,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert("Asia/Shanghai")
    return df.sort_values("ts_utc").reset_index(drop=True)


def build_dataset(symbol: str) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    c, h, l = d["close"], d["high"], d["low"]
    tr = pd.Series(np.maximum(h - l, np.maximum((h - c.shift(1)).abs(), (l - c.shift(1)).abs())),
                   index=d.index)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    up = h.diff(); dn = -l.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    dx_ = 100 * (plus.ewm(alpha=1 / 14, adjust=False).mean()
                 - minus.ewm(alpha=1 / 14, adjust=False).mean()).abs() / (
        (plus.ewm(alpha=1 / 14, adjust=False).mean()
         + minus.ewm(alpha=1 / 14, adjust=False).mean()).replace(0, np.nan))
    d["adx"] = dx_.ewm(alpha=1 / 14, adjust=False).mean()
    d["lr"] = np.log(c / c.shift(1))

    rows = []
    cur = GRID_START
    end = df1m["ts_cn"].max()
    while cur + timedelta(days=3) <= end:
        sub = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < cur + timedelta(days=3))]
        if len(sub) < 500:
            cur += timedelta(days=3)
            continue
        rng72 = float(f["rng72"].asof(cur.tz_convert("UTC") - timedelta(hours=1)))
        width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub), CAP, 10, width, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
            lock_levels=6, disaster_buffer=0.06,
        )
        dsub = sub.set_index("ts_utc").resample("1D").agg(
            {"high": "max", "low": "min", "close": "last"}
        ).dropna()
        sess_range = (float(dsub["high"].max()) - float(dsub["low"].min())) / float(
            sub["close"].iloc[-1]
        )
        lr_ = np.log(dsub["close"] / dsub["close"].shift(1)).dropna()
        sess_er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0

        before = d[d.index < cur.tz_convert("UTC")]
        def er_window(n):
            if len(before) < n + 1:
                return np.nan
            cl = before["close"].iloc[-(n + 1):].to_numpy()
            diffs = np.abs(np.diff(cl))
            return float(abs(cl[-1] - cl[0]) / diffs.sum()) if diffs.sum() > 0 else 0.0
        er3 = er_window(3)
        er5 = er_window(5)
        er10 = er_window(10)
        atr_c = float(before["atr"].iloc[-1] / before["close"].iloc[-1]) if len(before) else np.nan
        rng5 = (float(before["high"].iloc[-5:].max()) - float(before["low"].iloc[-5:].min())) \
            / float(before["close"].iloc[-1]) if len(before) >= 5 else np.nan
        rng10 = (float(before["high"].iloc[-10:].max()) - float(before["low"].iloc[-10:].min())) \
            / float(before["close"].iloc[-1]) if len(before) >= 10 else np.nan
        hh10 = float(before["high"].rolling(10).max().iloc[-1]) if len(before) >= 10 else np.nan
        ll10 = float(before["low"].rolling(10).min().iloc[-1]) if len(before) >= 10 else np.nan
        pos10 = (float(before["close"].iloc[-1]) - ll10) / (hh10 - ll10) if hh10 and hh10 > ll10 else np.nan
        ret5 = abs(float(before["close"].iloc[-1] / before["close"].iloc[-6] - 1)) if len(before) >= 6 else np.nan
        ret10 = abs(float(before["close"].iloc[-1] / before["close"].iloc[-11] - 1)) if len(before) >= 11 else np.nan
        vol20 = float(before["lr"].iloc[-20:].std()) if len(before) >= 20 else np.nan
        adx = float(before["adx"].iloc[-1]) if len(before) else np.nan
        rows.append(
            {
                "start": cur, "ret": res["net_pnl_pct"] / 100.0,
                "close": float(sub["close"].iloc[-1]), "stopped": bool(res["stopped"]),
                "sess_rng": sess_range, "sess_er": sess_er,
                "rng72": rng72, "atr_c": atr_c, "er3": er3, "er5": er5, "er10": er10,
                "rng5": rng5, "rng10": rng10, "adx": adx, "pos10": pos10,
                "ret5": ret5, "ret10": ret10, "vol20": vol20,
            }
        )
        cur += timedelta(days=3)
    df = pd.DataFrame(rows)
    df["p1_rng"] = df["sess_rng"].shift(1)
    df["p1_er"] = df["sess_er"].shift(1)
    df["p2_rng"] = df["sess_rng"].shift(2)
    df["p2_er"] = df["sess_er"].shift(2)
    rq, eq = df["sess_rng"].median(), df["sess_er"].median()
    df["calm"] = ((df["sess_rng"] <= rq) & (df["sess_er"] <= eq)).astype(int)
    df["year"] = df["start"].dt.year
    return df


def overlay(rows: pd.DataFrame, raw: np.ndarray) -> np.ndarray:
    out = np.zeros(len(rows), dtype=bool)
    last_stop = -10**9
    stop_close = None
    prev = None
    stopped = rows["stopped"].to_numpy()
    for i, row in enumerate(rows.itertuples()):
        ok = bool(raw[i])
        if i - last_stop <= 1:
            ok = False
        if ok and stop_close is not None and prev is not None:
            if abs(prev / stop_close - 1) < 0.05:
                ok = False
        if ok:
            out[i] = True
            if stopped[i]:
                last_stop = i
                stop_close = row.close
        prev = row.close
    return out


def period_cum(rows: pd.DataFrame, dep: np.ndarray, years) -> float:
    m = np.isin(rows["year"], years)
    r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)[m]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    btc_feat = None
    all_df = {}
    for sym in symbols:
        print(f"building {sym} dataset ...", flush=True)
        all_df[sym] = build_dataset(sym)
    # cross-coin BTC features
    btc = all_df["BTCUSDT"]
    btc_map = {s: (rng, er) for s, rng, er in zip(btc["start"], btc["rng72"], btc["er5"])}
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = all_df[sym]
        vals = [btc_map.get(s, (np.nan, np.nan)) for s in df["start"]]
        df["btc_rng72"] = [v[0] for v in vals]
        df["btc_er5"] = [v[1] for v in vals]
    all_df["BTCUSDT"]["btc_rng72"] = all_df["BTCUSDT"]["rng72"]
    all_df["BTCUSDT"]["btc_er5"] = all_df["BTCUSDT"]["er5"]

    for sym in symbols:
        df = all_df[sym]
        print(f"\n=== {sym}：ML 平静分类器（滚动前推） ===")
        results = {}
        for thr in THRESHOLDS:
            dep_all = np.zeros(len(df), dtype=bool)
            precisions = []
            for ty in TEST_YEARS:
                tr = df[df["year"] < ty]
                te = df[df["year"] == ty]
                Xtr = tr[FEATURES].fillna(tr[FEATURES].median())
                Xte = te[FEATURES].fillna(tr[FEATURES].median())
                mdl = HistGradientBoostingClassifier(
                    max_iter=300, learning_rate=0.05, max_depth=4,
                    min_samples_leaf=20, random_state=0,
                )
                mdl.fit(Xtr, tr["calm"])
                p = mdl.predict_proba(Xte)[:, 1]
                deploy = p >= thr
                idx = te.index[deploy]
                dep_all[idx] = True
                precisions.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
            dep = overlay(df, dep_all)
            cum = period_cum(df, dep, TEST_YEARS)
            results[thr] = {"cum": cum, "n": int(dep_all.sum()),
                            "prec": round(float(np.nanmean(precisions)) * 100, 1) if precisions else None}
        # threshold selected on training: per-year grid return on train
        sel_dep = np.zeros(len(df), dtype=bool)
        sel_prec = []
        for ty in TEST_YEARS:
            tr = df[df["year"] < ty]
            Xtr = tr[FEATURES].fillna(tr[FEATURES].median())
            mdl = HistGradientBoostingClassifier(
                max_iter=300, learning_rate=0.05, max_depth=4,
                min_samples_leaf=20, random_state=0)
            mdl.fit(Xtr, tr["calm"])
            best_thr, best_c = None, -10**9
            for thr in THRESHOLDS:
                trp = mdl.predict_proba(Xtr)[:, 1]
                trdep = overlay(tr, trp >= thr)
                c = period_cum(tr, trdep, list(range(2020, ty)))
                if c > best_c:
                    best_thr, best_c = thr, c
            te = df[df["year"] == ty]
            Xte = te[FEATURES].fillna(tr[FEATURES].median())
            p = mdl.predict_proba(Xte)[:, 1]
            deploy = p >= best_thr
            idx = te.index[deploy]
            sel_dep[idx] = True
            sel_prec.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
        dep = overlay(df, sel_dep)
        print(f"  阈值 0.5: {results[0.5]['cum']:+.2f}% ({results[0.5]['n']}部署, P(平静|部署)={results[0.5]['prec']}%)")
        print(f"  阈值 0.6: {results[0.6]['cum']:+.2f}% ({results[0.6]['n']}部署, P(平静|部署)={results[0.6]['prec']}%)")
        print(f"  阈值 0.7: {results[0.7]['cum']:+.2f}% ({results[0.7]['n']}部署, P(平静|部署)={results[0.7]['prec']}%)")
        print(f"  训练选阈值: {period_cum(df, dep, TEST_YEARS):+.2f}% "
              f"({int(dep.sum())}部署, P(平静|部署)={round(float(np.nanmean(sel_prec))*100,1) if sel_prec else None}%)")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
