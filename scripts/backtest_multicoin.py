"""Multi-coin per-coin calibration + portfolio backtest (BTC/ETH/SOL).

Each coin gets its OWN detector parameters via walk-forward (select on prior
3 years by training cumulative return, blind test 2023-2026). Same strategy
skeleton: L10, weekly cadence, cooldown 1w + 5% distance, lockdown 6,
disaster 6%, width clip(rng72, 2%, 6%), maker 0.01%/taker 0.04%.

Per-coin candidate grid (small, pre-registered):
  rng72 band: {[2%,5%], [3%,6%], [3%,8%], [4%,8%], [4%,10%]}
  pw_er threshold: {0.35, 0.45, 0.55}

Portfolio: equal notional across the 3 coins (each balance share 1/3);
weekly return = mean of the coins' weekly grid returns. Reports combined
return / DD / per-year and the weekly-PnL correlation between coins.

Usage:
  python scripts/backtest_multicoin.py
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

from backtest_fleet_ab import build_our_weeks  # noqa: E402
from regime_research import build_features  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
CAP = 10_000.0
TEST_YEARS = (2023, 2024, 2025, 2026)
BANDS = [(0.02, 0.05), (0.03, 0.06), (0.03, 0.08), (0.04, 0.08), (0.04, 0.10)]
ER_THRS = (0.35, 0.45, 0.55)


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


def build_coin(symbol: str) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1)
    ers = []
    for ws in w["week_start"]:
        lo = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo)
                & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            ers.append(np.nan)
            continue
        lr_ = sub["lr"]
        ers.append(float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0)
    w["pw_er"] = ers
    return w


def overlay(weeks: pd.DataFrame, raw: np.ndarray) -> np.ndarray:
    out = np.zeros(len(weeks), dtype=bool)
    last_stop = -10**9
    stop_close = None
    prev = None
    stopped = weeks["stopped"].to_numpy()
    for i, row in enumerate(weeks.itertuples()):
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
                stop_close = row.week_close
        prev = row.week_close
    return out


def deploy_for(weeks: pd.DataFrame, rlo: float, rhi: float, er_thr: float) -> np.ndarray:
    raw = (weeks["rng72"] >= rlo) & (weeks["rng72"] <= rhi) & (weeks["pw_er"] < er_thr)
    return overlay(weeks, raw.to_numpy())


def year_ret(weeks: pd.DataFrame, dep: np.ndarray, year: int) -> float:
    m = weeks["year"].to_numpy() == year
    r = np.where(m & dep, weeks["ret"].to_numpy(), 0.0)
    r = r[m]
    return float((1 + r).prod() - 1) * 100


def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    coins = {}
    for sym in symbols:
        print(f"building {sym} weekly table ...", flush=True)
        coins[sym] = build_coin(sym)

    # per-coin walk-forward selection
    per_coin_ret = {}
    for sym in symbols:
        w = coins[sym]
        print(f"\n=== {sym} 逐币校准（滚动前推） ===")
        rets = pd.Series(0.0, index=w["week_start"])
        for ty in TEST_YEARS:
            train = list(range(ty - 3, ty))
            best, best_c = None, -10**9
            for (rlo, rhi) in BANDS:
                for er_thr in ER_THRS:
                    dep = deploy_for(w, rlo, rhi, er_thr)
                    tm = np.isin(w["year"].to_numpy(), train)
                    r = np.where(tm & dep, w["ret"].to_numpy(), 0.0)[tm]
                    c = float((1 + r).prod() - 1) * 100
                    if c > best_c:
                        best, best_c = (rlo, rhi, er_thr), c
            rlo, rhi, er_thr = best
            dep = deploy_for(w, rlo, rhi, er_thr)
            m = w["year"].to_numpy() == ty
            r = np.where(m & dep, w["ret"].to_numpy(), 0.0)
            rets.iloc[np.flatnonzero(m)] = r[m]
            print(f"  {ty}: 选中 rng[{rlo*100:.0f}%,{rhi*100:.0f}%] ER<{er_thr} "
                  f"(训练 {best_c:+.2f}%) -> 盲测 {year_ret(w, dep, ty):+.2f}%", flush=True)
        per_coin_ret[sym] = rets
        blind = 1.0
        for ty in TEST_YEARS:
            m = w["year"].to_numpy() == ty
            r = rets.iloc[m].to_numpy()
            blind *= 1 + float((1 + r).prod() - 1)
        print(f"  {sym} 盲测累计（2023-2026）: {(blind-1)*100:+.2f}%")

    # portfolio: equal notional shares -> mean weekly returns
    pf = pd.DataFrame({sym: per_coin_ret[sym] for sym in symbols}).dropna()
    pf_mean = pf.mean(axis=1)
    pf_mean = pf_mean.sort_index()
    eq = (1 + pf_mean.to_numpy()).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = -float(((eq - peak) / peak).min()) * 100
    cum = float(eq[-1] - 1) * 100
    print("\n=== 组合（3 币等权）===")
    print(f"盲测累计（2023-2026）: {cum:+.2f}% | 最大回撤 {dd:.2f}%")
    print("各币周收益相关性:")
    print(pf.corr().round(3).to_string())
    print("各年组合收益:")
    for y in range(2023, 2027):
        m = pf_mean.index.year == y
        r = pf_mean[m]
        if len(r):
            print(f"  {y}: {float((1+r.to_numpy()).prod()-1)*100:+.2f}%")

    out = os.path.join(ROOT, "output", "backtest_multicoin.csv")
    pd.DataFrame({**{sym: per_coin_ret[sym] for sym in symbols},
                  "portfolio": pf_mean}).reset_index().rename(columns={"index": "week_start"}).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
