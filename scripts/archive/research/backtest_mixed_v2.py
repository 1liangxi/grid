"""Mixed v2: fixed grid on high-p ranges, LOW-FREQ re-anchor on high-conf trend,
flat on the middle band.  Track re-anchor frequency for executability."""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import to_arrays  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def main() -> None:
    t0 = time.time()
    sym = os.environ.get("SYM", "SOLUSDT")
    df = load_cached(sym)
    btc = load_cached("BTCUSDT")
    idx = set(df["start"]).intersection(btc["start"])
    df = df[df["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    df["btc_rng72"] = btc["rng72"]
    df["btc_er5"] = btc["er5"]
    df["btc_fnd_last"] = btc["fnd_last"]
    df["btc_fnd7"] = btc["fnd7_mean"]
    df["btc_fnd30"] = btc["fnd30_mean"]
    feats = FEATURES + FUND_ALL
    p_all = np.full(len(df), np.nan)
    id_ident = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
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
        pos = np.flatnonzero((df["year"] == ty).to_numpy())
        p_all[pos] = mdl.predict_proba(Xte)[:, 1]
        id_ident[pos[p_all[pos] >= best_thr]] = True
    id_ident = overlay(df, id_ident)

    df1m = load_1m(sym)
    for tr_low in (float(os.environ.get("TRLOW", "0.30")),):
        for re_pct in (float(os.environ.get("RE", "0.04")),):
            trend_zone = (~id_ident) & (p_all < tr_low)
            mid_zone = (~id_ident) & (p_all >= tr_low)
            rets = df["ret"].to_numpy().copy()
            # identified -> fixed grid (keep dataset ret)
            # trend zone -> low-freq re-anchor
            re_freq, re_fees = [], []
            for i in df.index[trend_zone]:
                r = df.loc[i]
                sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
                if len(sub) < 500:
                    continue
                rp = float(np.clip(r["rng72"], 0.02, 0.06))
                res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                        FUNDING, skip_band=0.25, funding_mode="both_pay",
                                        reanchor_pct=re_pct, lock_levels=LOCK)
                rets[i] = res["net_pnl_pct"] / 100.0
                re_freq.append(res.get("n_reanchor", 0))
                re_fees.append(res["fees"])
            # middle zone -> flat
            rets[mid_zone] = 0.0
            m = np.isin(df["year"].to_numpy(), TEST_YEARS)
            r = rets[m]
            cum = float((1 + r).prod() - 1) * 100
            by = {}
            for ty in TEST_YEARS:
                mm = (df["year"] == ty).to_numpy()
                rr = rets[mm]
                by[ty] = round(float((1 + rr).prod() - 1) * 100, 2)
            freq = np.mean(re_freq) if re_freq else 0
            maxf = max(re_freq) if re_freq else 0
            fees = sum(re_fees)
            print(f"trend_p<{tr_low} reanchor={re_pct*100:.0f}%: blind={cum:+7.2f}% "
                  f"years={by} trend_n={int(trend_zone.sum())} mid_n={int(mid_zone.sum())} "
                  f"avg_reanchor={freq:.1f}/sess max={maxf} fees=${fees:,.0f} "
                  f"({fees/CAP*100:.1f}% cap)", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
