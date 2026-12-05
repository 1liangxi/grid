"""OI feature harness for SOL (ready, waits for data accumulation).

Binance openInterestHist keeps only the latest 30d.  Bybit's public OI endpoint
can page back 90d, and ``fetch_bybit_oi_ratio.py`` stores it with
``market='bybit'``.  This harness:
  1. checks how many days of OI history are stored;
  2. builds causal OI features (level, 24h change, OI-price divergence) for the
     3-day session ML;
  3. when >= 90 days are available, runs the SOL price+funding+OI walk-forward.

Usage:
  python scripts/backtest_oi_ready.py
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay, period_cum, FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS, THRESHOLDS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402

FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]
MIN_DAYS = 90


def oi_market() -> str:
    """Return 'bybit' when 90d Bybit OI is present, otherwise legacy 'fapi'."""
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    row = conn.execute(
        "SELECT COUNT(*) FROM open_interest "
        "WHERE market='bybit' AND symbol='SOLUSDT' AND timeframe='1h'"
    ).fetchone()
    conn.close()
    return "bybit" if row and row[0] > 0 else "fapi"


def oi_coverage() -> tuple[int, int, int]:
    """Return (days_covered, first_ts_ms, last_ts_ms) for SOL 1h OI."""
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    market = oi_market()
    row = conn.execute(
        "SELECT MIN(ts_utc), MAX(ts_utc) FROM open_interest "
        "WHERE market=? AND symbol='SOLUSDT' AND timeframe='1h'",
        (market,),
    ).fetchone()
    conn.close()
    if not row or row[0] is None:
        return 0, 0, 0
    days = math.ceil((row[1] - row[0]) / 86_400_000)
    return days, row[0], row[1]


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def build_oi_features(sol: pd.DataFrame) -> pd.DataFrame:
    """Causal OI features per 3d session: level rank, 24h chg, OI-price div."""
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    market = oi_market()
    rows = pd.read_sql_query(
        "SELECT ts_utc, oi FROM open_interest WHERE market=? AND symbol='SOLUSDT' "
        "AND timeframe='1h' ORDER BY ts_utc",
        conn,
        params=(market,),
    )
    conn.close()
    if rows.empty:
        return pd.DataFrame(index=sol.index)
    oi = pd.Series(rows["oi"].to_numpy(),
                   index=pd.to_datetime(rows["ts_utc"], unit="ms", utc=True))
    oi = oi[~oi.index.duplicated(keep="last")].sort_index()
    oi24 = oi - oi.shift(24)
    out = []
    for s in sol["start"]:
        s_utc = s.tz_convert("UTC")
        w = oi[oi.index < s_utc]
        if len(w) < 48:
            out.append((np.nan, np.nan, np.nan))
            continue
        rank = float((w.iloc[-1] > w.iloc[-168:]).mean()) if len(w) >= 168 else np.nan
        chg = float(oi24.asof(s_utc - timedelta(hours=1))) if not np.isnan(
            oi24.asof(s_utc - timedelta(hours=1))) else np.nan
        out.append((rank, chg, float(w.iloc[-1])))
    return pd.DataFrame(out, columns=["oi_rank7d", "oi_chg24h", "oi_level"])


def main() -> None:
    days, first, last = oi_coverage()
    need = max(0, MIN_DAYS - days)
    print(f"OI coverage: {days} days (need {MIN_DAYS}) -> "
          f"{'READY' if days >= MIN_DAYS else f'still {need} days to accumulate'}")
    if days < MIN_DAYS:
        if first:
            eta = datetime.fromtimestamp(last / 1000, timezone.utc) + timedelta(days=need)
            print(f"  ETA: {eta.strftime('%Y-%m-%d')} UTC (coverage starts "
                  f"{datetime.fromtimestamp(first/1000, timezone.utc).strftime('%Y-%m-%d')})")
        return

    t0 = time.time()
    sol = load_cached("SOLUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(sol["start"]).intersection(btc["start"])
    sol = sol[sol["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    sol["btc_rng72"] = btc["rng72"]
    sol["btc_er5"] = btc["er5"]
    sol["btc_fnd_last"] = btc["fnd_last"]
    sol["btc_fnd7"] = btc["fnd7_mean"]
    sol["btc_fnd30"] = btc["fnd30_mean"]
    oi_f = build_oi_features(sol)
    sol = pd.concat([sol, oi_f], axis=1)
    OI = ["oi_rank7d", "oi_chg24h", "oi_level"]
    feats = FEATURES + FUND_ALL + OI
    print(f"OI features ready ({time.time()-t0:.0f}s), running walk-forward...")
    dep_all = np.zeros(len(sol), dtype=bool)
    precs = []
    for ty in TEST_YEARS:
        tr = sol[sol["year"] < ty]
        te = sol[sol["year"] == ty]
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
        p = mdl.predict_proba(Xte)[:, 1]
        deploy = p >= best_thr
        dep_all[np.flatnonzero((sol["year"] == ty).to_numpy())[deploy]] = True
        precs.append(float(te["calm"].to_numpy()[deploy].mean()) if deploy.any() else np.nan)
    dep = overlay(sol, dep_all)
    cum = period_cum(sol, dep, TEST_YEARS)
    print(f"SOL price+fund+OI blind: {cum:+.2f}% n={int(dep.sum())} "
          f"P(calm)={np.nanmean(precs)*100:.0f}%")


if __name__ == "__main__":
    main()
