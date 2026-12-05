"""Multi-coin v2: per-coin calibration INCLUDING grid width bounds (frozen).

Previous multi-coin test calibrated only the detector (band/ER) and kept the
BTC grid skeleton (width clip 2-6%). v2 also calibrates the width bounds, and
uses FROZEN selection (pick once on 2020-2022 training, blind 2023-2026)
instead of per-year re-selection to reduce selection noise.

Candidates per coin: width bounds {[2,6],[3,8],[5,12]} x band {[3,6],[3,8],
[4,8],[4,10]} x ER {0.35,0.45,0.55} = 36 combos. Levels fixed at 10.

Usage:
  python scripts/backtest_multicoin_v2.py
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
TRAIN_YEARS = (2020, 2021, 2022)
TEST_YEARS = (2023, 2024, 2025, 2026)
WIDTHS = [(0.02, 0.06), (0.03, 0.08), (0.05, 0.12)]
BANDS = [(0.03, 0.06), (0.03, 0.08), (0.04, 0.08), (0.04, 0.10)]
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


def build_coin(symbol: str, wlo: float, whi: float) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                        feature_shift_hours=1, width_lo=wlo, width_hi=whi)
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


def deploy_for(w: pd.DataFrame, rlo: float, rhi: float, er_thr: float) -> np.ndarray:
    raw = (w["rng72"] >= rlo) & (w["rng72"] <= rhi) & (w["pw_er"] < er_thr)
    return overlay(w, raw.to_numpy())


def period_cum(w: pd.DataFrame, dep: np.ndarray, years) -> float:
    m = np.isin(w["year"].to_numpy(), years)
    r = np.where(m & dep, w["ret"].to_numpy(), 0.0)[m]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    summary = {}
    for sym in symbols:
        print(f"\n=== {sym}（冻结选参：训练 2020-2022，盲测 2023-2026） ===", flush=True)
        best = None
        best_c = -10**9
        tables = {}
        for (wlo, whi) in WIDTHS:
            w = build_coin(sym, wlo, whi)
            tables[(wlo, whi)] = w
            for (rlo, rhi) in BANDS:
                for er_thr in ER_THRS:
                    dep = deploy_for(w, rlo, rhi, er_thr)
                    c = period_cum(w, dep, TRAIN_YEARS)
                    if c > best_c:
                        best, best_c = (wlo, whi, rlo, rhi, er_thr), c
        wlo, whi, rlo, rhi, er_thr = best
        w = tables[(wlo, whi)]
        dep = deploy_for(w, rlo, rhi, er_thr)
        blind = period_cum(w, dep, TEST_YEARS)
        yrs = {y: round(period_cum(w, dep, [y]), 2) for y in TEST_YEARS}
        print(f"  选中: 宽度[{wlo*100:.0f}%,{whi*100:.0f}%] rng[{rlo*100:.0f}%,{rhi*100:.0f}%] "
              f"ER<{er_thr} (训练 {best_c:+.2f}%)")
        print(f"  盲测累计: {blind:+.2f}% | 逐年 {yrs} | 部署 {int(dep.sum())} 周")
        summary[sym] = {"config": best, "blind": blind, "years": yrs, "deployed": int(dep.sum())}

    print("\n=== 汇总 ===")
    for sym, s in summary.items():
        print(f"  {sym}: 盲测 {s['blind']:+.2f}% | 部署 {s['deployed']} 周 | 配置 {s['config']}")

    out = os.path.join(ROOT, "output", "backtest_multicoin_v2.csv")
    pd.DataFrame(
        [{"symbol": k, "blind_pct": v["blind"], "deployed": v["deployed"], "config": str(v["config"])}
         for k, v in summary.items()]
    ).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
