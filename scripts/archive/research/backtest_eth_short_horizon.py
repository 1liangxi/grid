"""ETH shorter-decision-horizon calm ML experiment (24h and 48h)."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import FEATURES, overlay, period_cum, load_1m  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    THRESHOLDS,
    add_funding_features,
    load_funding_series,
)
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
GRID_START = pd.Timestamp("2020-09-20 00:00", tz="Asia/Shanghai")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def build_horizon(symbol: str, horizon_hours: int) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    c = d["close"]
    tr = pd.Series(
        np.maximum(
            d["high"] - d["low"],
            np.maximum((d["high"] - c.shift(1)).abs(), (d["low"] - c.shift(1)).abs()),
        ),
        index=d.index,
    )
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    up = d["high"].diff()
    dn = -d["low"].diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    dx_ = 100 * (plus.ewm(alpha=1 / 14, adjust=False).mean() - minus.ewm(alpha=1 / 14, adjust=False).mean()).abs() / (
        (plus.ewm(alpha=1 / 14, adjust=False).mean() + minus.ewm(alpha=1 / 14, adjust=False).mean()).replace(0, np.nan)
    )
    d["adx"] = dx_.ewm(alpha=1 / 14, adjust=False).mean()
    d["lr"] = np.log(c / c.shift(1))
    rows = []
    cur = GRID_START
    end = df1m["ts_cn"].max()
    while cur + timedelta(hours=horizon_hours) <= end:
        sub = df1m[
            (df1m["ts_cn"] >= cur)
            & (df1m["ts_cn"] < cur + timedelta(hours=horizon_hours))
        ]
        min_bars = horizon_hours * 45
        if len(sub) < min_bars:
            cur += timedelta(hours=horizon_hours)
            continue
        cutoff = cur.tz_convert("UTC") - timedelta(hours=1)
        rng72 = float(f["rng72"].asof(cutoff))
        width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub),
            CAP,
            10,
            width,
            MAKER_FEE,
            TAKER_FEE,
            FUNDING,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode="both_pay",
            lock_levels=6,
            disaster_buffer=0.06,
        )
        dsub = sub.set_index("ts_utc").resample("1D").agg(
            {"high": "max", "low": "min", "close": "last"}
        ).dropna()
        sess_range = (
            float(dsub["high"].max()) - float(dsub["low"].min())
        ) / float(sub["close"].iloc[-1]) if len(dsub) else 0.0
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
        rng5 = (float(before["high"].iloc[-5:].max()) - float(before["low"].iloc[-5:].min())) / float(before["close"].iloc[-1]) if len(before) >= 5 else np.nan
        rng10 = (float(before["high"].iloc[-10:].max()) - float(before["low"].iloc[-10:].min())) / float(before["close"].iloc[-1]) if len(before) >= 10 else np.nan
        hh10 = float(before["high"].rolling(10).max().iloc[-1]) if len(before) >= 10 else np.nan
        ll10 = float(before["low"].rolling(10).min().iloc[-1]) if len(before) >= 10 else np.nan
        pos10 = (float(before["close"].iloc[-1]) - ll10) / (hh10 - ll10) if hh10 and hh10 > ll10 else np.nan
        ret5 = abs(float(before["close"].iloc[-1] / before["close"].iloc[-6] - 1)) if len(before) >= 6 else np.nan
        ret10 = abs(float(before["close"].iloc[-1] / before["close"].iloc[-11] - 1)) if len(before) >= 11 else np.nan
        vol20 = float(before["lr"].iloc[-20:].std()) if len(before) >= 20 else np.nan
        adx = float(before["adx"].iloc[-1]) if len(before) else np.nan
        rows.append(
            {
                "start": cur,
                "ret": res["net_pnl_pct"] / 100.0,
                "close": float(sub["close"].iloc[-1]),
                "stopped": bool(res["stopped"]),
                "sess_rng": sess_range,
                "sess_er": sess_er,
                "rng72": rng72,
                "atr_c": atr_c,
                "er3": er3,
                "er5": er5,
                "er10": er10,
                "rng5": rng5,
                "rng10": rng10,
                "adx": adx,
                "pos10": pos10,
                "ret5": ret5,
                "ret10": ret10,
                "vol20": vol20,
            }
        )
        cur += timedelta(hours=horizon_hours)
    df = pd.DataFrame(rows)
    df["p1_rng"] = df["sess_rng"].shift(1)
    df["p1_er"] = df["sess_er"].shift(1)
    df["p2_rng"] = df["sess_rng"].shift(2)
    df["p2_er"] = df["sess_er"].shift(2)
    rq, eq = df["sess_rng"].median(), df["sess_er"].median()
    df["calm"] = ((df["sess_rng"] <= rq) & (df["sess_er"] <= eq)).astype(int)
    df["year"] = df["start"].dt.year
    return df


def walk_forward(df: pd.DataFrame, feats: list[str]):
    sel_dep = np.zeros(len(df), dtype=bool)
    precs = []
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = [c for c in feats if tr[c].nunique() > 1]
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["calm"])
        best_thr, best_c = None, -10**9
        for thr in THRESHOLDS:
            p_tr = mdl.predict_proba(Xtr)[:, 1]
            d = overlay(tr, p_tr >= thr)
            c = period_cum(tr, d, list(range(2020, ty)))
            if c > best_c:
                best_thr, best_c = thr, c
        p = mdl.predict_proba(Xte)[:, 1]
        deploy = p >= best_thr
        idx = te.index[deploy]
        sel_dep[idx] = True
        precs.append(float(te.loc[idx, "calm"].mean()) if deploy.any() else np.nan)
    dep = overlay(df, sel_dep)
    return period_cum(df, dep, TEST_YEARS), int(dep.sum()), np.nanmean(precs) * 100


def main() -> None:
    t0 = time.time()
    sym = "ETHUSDT"
    for hh in (24, 48):
        print(f"\n=== ETH horizon {hh}h ===", flush=True)
        df = build_horizon(sym, hh)
        df = add_funding_features(df, load_funding_series(sym))
        # add btc features from 3d cached base for convenience
        from backtest_identifiability_auc import load_base
        btc_base = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
        btc_map = {
            s: (r, e, fl, f7, f30)
            for s, r, e, fl, f7, f30 in zip(
                btc_base["start"], btc_base["rng72"], btc_base["er5"],
                btc_base["fnd_last"], btc_base["fnd7_mean"], btc_base["fnd30_mean"])
        }
        vals = [btc_map.get(s, (np.nan,) * 5) for s in df["start"]]
        df["btc_rng72"] = [v[0] for v in vals]
        df["btc_er5"] = [v[1] for v in vals]
        df["btc_fnd_last"] = [v[2] for v in vals]
        df["btc_fnd7"] = [v[3] for v in vals]
        df["btc_fnd30"] = [v[4] for v in vals]
        cum, n, prec = walk_forward(df, FEATURES + FUND_ALL)
        print(f"  base calm ML: cum={cum:+.2f}% n={n} prec={prec:.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
