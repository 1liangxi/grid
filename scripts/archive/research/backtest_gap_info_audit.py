"""Information audit: what distinguishes missed true-range weeks (range starts)
from polluted trend weeks?  Tests volume, funding, and cross-coin features --
price features have already failed.

Strictly diagnostic: compares causal features (known at Monday 00:00) of:
  - MISS: true range weeks B0 missed   (the +78% opportunity)
  - POLL: deployed weeks that were NOT true range (the -6% cost)

Usage:
  python scripts/backtest_gap_info_audit.py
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

from backtest_detector_replacement_wf import overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402


def prior_week_er(d: pd.DataFrame, ws: pd.Timestamp) -> float:
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def weekly_volume(ws_list: list) -> pd.Series:
    """Mean 1m volume per week, indexed by week start."""
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    out = {}
    for ws in ws_list:
        a = int(ws.tz_convert("UTC").timestamp() * 1000)
        b = int((ws + timedelta(days=7)).tz_convert("UTC").timestamp() * 1000)
        v = conn.execute(
            "SELECT AVG(volume) FROM candles WHERE market='perp' AND symbol='BTCUSDT' "
            "AND timeframe='1m' AND ts_utc>=? AND ts_utc<?", (a, b)).fetchone()[0]
        out[ws] = float(v) if v else np.nan
    conn.close()
    return pd.Series(out)


def coin_weekly_rng(sym: str, ws_list: list) -> dict:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, high, low, close, volume FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn, params=(sym,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert("Asia/Shanghai")
    out = {}
    for ws in ws_list:
        sub = df[(df["ts_cn"] >= ws) & (df["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            out[ws] = (np.nan, np.nan, np.nan)
            continue
        o = sub["close"].iloc[0]
        rng = (sub["high"].max() - sub["low"].min()) / o
        lr_ = np.log(sub["close"] / sub["close"].shift(1)).dropna()
        er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        vol = float(sub["volume"].mean())
        out[ws] = (rng, er, vol)
    return out


def load_funding(sym: str) -> pd.Series:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    rows = conn.execute(
        "SELECT funding_time, funding_rate FROM funding WHERE symbol=? ORDER BY funding_time",
        (sym,),
    ).fetchall()
    conn.close()
    idx = np.array([r[0] // 28_800_000 * 28_800_000 for r in rows])
    s = pd.Series([r[1] for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                        feature_shift_hours=1)
    w["pw_er"] = [prior_week_er(d, ws) for ws in w["week_start"]]
    print(f"weeks: {len(w)} ({time.time()-t0:.0f}s)", flush=True)

    rows = []
    for ws in w["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            rows.append((np.nan, np.nan))
            continue
        o = sub["close"].iloc[0]
        rng = (sub["high"].max() - sub["low"].min()) / o
        lr_ = np.log(sub["close"] / sub["close"].shift(1)).dropna()
        er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0
        rows.append((rng, er))
    w["actual_rng"], w["actual_er"] = zip(*rows)

    # volume per week (1m avg)
    vol_s = weekly_volume(list(w["week_start"]))
    w["vol_1m"] = [vol_s.get(ws, np.nan) for ws in w["week_start"]]
    # prior-week volume (causal)
    w["vol_prior"] = w["vol_1m"].shift(1)
    w["vol_ratio"] = w["vol_1m"] / w["vol_prior"]

    # funding features (causal: prior week rates)
    fund = load_funding("BTCUSDT")
    fw = []
    for ws in w["week_start"]:
        ws_utc = ws.tz_convert("UTC")
        pr = fund[(fund.index >= (ws_utc - timedelta(days=7)).timestamp() * 1000) &
                  (fund.index < ws_utc.timestamp() * 1000)]
        fw.append(float(pr.mean()) if len(pr) >= 5 else np.nan)
    w["fnd_prior"] = fw
    w["fnd_prior_abs"] = w["fnd_prior"].abs()

    # cross-coin prior-week range (causal): ETH/SOL ranges of the PRIOR week
    ws_list = list(w["week_start"])
    eth_all = coin_weekly_rng("ETHUSDT", [ws - timedelta(days=7) for ws in ws_list])
    sol_all = coin_weekly_rng("SOLUSDT", [ws - timedelta(days=7) for ws in ws_list])
    w["eth_prior_rng"] = [eth_all.get(ws, (np.nan, np.nan, np.nan))[0] for ws in ws_list]
    w["sol_prior_rng"] = [sol_all.get(ws, (np.nan, np.nan, np.nan))[0] for ws in ws_list]
    print(f"features built ({time.time()-t0:.0f}s)", flush=True)

    true_rng = (w["actual_rng"] >= 0.02) & (w["actual_rng"] <= 0.08) & (w["actual_er"] < 0.5)
    b0 = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < 0.45)
    dep = overlay(w, b0.to_numpy())
    miss = (~dep) & true_rng.to_numpy()
    poll = dep & (~true_rng.to_numpy())

    feats = ["rng72", "pw_er", "er24", "vol_1m", "vol_prior", "vol_ratio",
             "fnd_prior", "fnd_prior_abs", "eth_prior_rng", "sol_prior_rng"]
    print("\n=== feature means: MISS (missed true range) vs POLL (false range) ===")
    print(f"  MISS n={int(miss.sum())}  POLL n={int(poll.sum())}")
    for c in feats:
        mm, mp = w.loc[miss, c].mean(), w.loc[poll, c].mean()
        sm, sp = w.loc[miss, c].std(), w.loc[poll, c].std()
        eff = (mm - mp) / max((sm + sp) / 2, 1e-9)
        print(f"  {c:14s} miss={mm:+.4f} poll={mp:+.4f} eff={eff:+.2f}")

    # also vs all deployed (precision question)
    hit = dep & true_rng.to_numpy()
    print("\n=== feature means: HIT (deployed true range) vs POLL ===")
    for c in feats:
        mh, mp = w.loc[hit, c].mean(), w.loc[poll, c].mean()
        sh, sp = w.loc[hit, c].std(), w.loc[poll, c].std()
        eff = (mh - mp) / max((sh + sp) / 2, 1e-9)
        print(f"  {c:14s} hit={mh:+.4f} poll={mp:+.4f} eff={eff:+.2f}")


if __name__ == "__main__":
    main()
