"""Range-only grid: causal weekly range detector + B2 grid (2020-2026).

Deployment rule: run the weekly grid ONLY when the detector says "range".
Detector uses information available at week start (Monday 00:00 CN, last
completed 1h bar) - strictly causal. Risk overlay (from the gate matrix):
after a disaster stop, stand down 1 week and require price to move >= 5%
from the stop week's close before redeploying.

Reference ceilings/floors:
  - IDEAL: deploy only in ex-post monthly "区间" months (uses lookahead,
    upper bound for what a perfect detector would earn)
  - D0: B2 baseline (ER24 < 0.30, no risk overlay)

Usage:
  python scripts/backtest_range_detector.py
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

CN_TZ = "Asia/Shanghai"
DB_PATH = os.path.join(ROOT, "data", "market.db")
START_MS = 1_577_836_800_000  # 2020-01-01 00:00 UTC
CAP = 10_000.0
LIVE_SCALE = 2400.0 / 400.0
COOL_WEEKS = 1
NEED_DIST = 0.05


def load_btc_1m() -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='BTCUSDT' AND timeframe='1m' AND ts_utc >= ? "
        "ORDER BY ts_utc",
        conn,
        params=(START_MS,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def add_prior_week_er(weeks: pd.DataFrame, df1m: pd.DataFrame) -> pd.DataFrame:
    """ER of the previous complete week (Mon-Mon, CN) per week start."""
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    lr = np.log(d["close"] / d["close"].shift(1))
    cn = d.index.tz_convert(CN_TZ)
    weeks = weeks.copy()
    ers = []
    for ws in weeks["week_start"]:
        lo = ws - timedelta(days=7)
        mask = (cn >= lo) & (cn < ws)
        sub = lr[mask]
        ers.append(float(abs(sub.sum()) / sub.abs().sum()) if sub.abs().sum() > 0 else 0.5)
    weeks["er_prev_week"] = ers
    return weeks


def apply_risk_overlay(weeks: pd.DataFrame, deploy: np.ndarray) -> tuple[np.ndarray, int]:
    """Cooldown + distance recovery after disaster-stopped weeks."""
    out = np.zeros(len(weeks), dtype=bool)
    last_stop_i = -10**9
    last_stop_close = None
    stops = 0
    prev_close: float | None = None
    for i, row in enumerate(weeks.itertuples()):
        ok = bool(deploy[i])
        if COOL_WEEKS and i - last_stop_i <= COOL_WEEKS:
            ok = False
        if ok and last_stop_close is not None and prev_close is not None:
            if abs(prev_close / last_stop_close - 1) < NEED_DIST:
                ok = False
        if ok:
            out[i] = True
            if row.stopped:
                last_stop_i = i
                last_stop_close = row.week_close
                stops += 1
        prev_close = row.week_close
    return out, stops


def stats(weeks: pd.DataFrame, deploy: np.ndarray) -> dict:
    ret = weeks["ret"].where(deploy, 0.0)
    cum = float((1 + ret).prod() - 1) * 100
    eq = (1 + ret).cumprod()
    dd = -float(((eq / eq.cummax()) - 1).min()) * 100
    return {
        "cum_pct": round(cum, 2),
        "maxdd_pct": round(dd, 2),
        "deployed": int(deploy.sum()),
        "weeks": int(len(weeks)),
        "trips": int(weeks.loc[deploy, "trips"].sum()),
        "fees": round(float(weeks.loc[deploy, "fees"].sum()), 0),
    }


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m (2020-2026) ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    print("building weekly grid table (B2 core, 2020-2026) ...", flush=True)
    weeks = build_our_weeks(df1m, f, rp_fixed=None)
    weeks = add_prior_week_er(weeks, df1m)
    print(f"weeks={len(weeks)} ({time.time()-t0:.0f}s)", flush=True)

    # ex-post monthly ground truth
    gt = pd.read_csv(os.path.join(ROOT, "output", "monthly_regime_btcusdt.csv"))
    q = "\u533a\u95f4"
    range_months = set(gt.loc[gt["type"] == q, "month"])
    week_month = weeks["week_start"].dt.strftime("%Y-%m")
    is_range_month = week_month.isin(range_months).to_numpy()

    # detectors (all causal, at week start)
    detectors = {
        "D0 ER24<0.30 (B2基线)": weeks["er24"].to_numpy() < 0.30,
        "D1 ER24<0.25": weeks["er24"].to_numpy() < 0.25,
        "D2 ER24<0.25+ADX<25": (weeks["er24"].to_numpy() < 0.25) & (weeks["adx14"].to_numpy() < 25),
        "D3 上周ER<0.30+ADX<22": (weeks["er_prev_week"].to_numpy() < 0.30) & (weeks["adx14"].to_numpy() < 22),
        "D4 波动0.03-0.06+ER24<0.30": (weeks["rng72"].to_numpy() >= 0.03) & (weeks["rng72"].to_numpy() <= 0.06) & (weeks["er24"].to_numpy() < 0.30),
        "D5 ER24<0.30+ADX<25": (weeks["er24"].to_numpy() < 0.30) & (weeks["adx14"].to_numpy() < 25),
        "IDEAL 月度区间(事后)": is_range_month,
    }

    rows = []
    for name, raw in detectors.items():
        if name.startswith("IDEAL"):
            deploy, stops = raw, int((raw & weeks["stopped"].to_numpy()).sum())
        else:
            deploy, stops = apply_risk_overlay(weeks, raw)
        st = stats(weeks, deploy)
        # range/trend month coverage
        rng_w = is_range_month
        tr_w = ~is_range_month
        cov_range = float(deploy[rng_w].mean()) if rng_w.any() else 0.0
        exp_trend = float(deploy[tr_w].mean()) if tr_w.any() else 0.0
        # per-year
        yr = {}
        for y, g in weeks.groupby("year"):
            ret = g["ret"].where(deploy[g.index], 0.0)
            yr[y] = round(float((1 + ret).prod() - 1) * 100, 2)
        row = {
            "detector": name,
            **st,
            "stops": stops,
            "range_coverage_pct": round(cov_range * 100, 1),
            "trend_exposure_pct": round(exp_trend * 100, 1),
        }
        for y, v in yr.items():
            row[f"y{y}"] = v
        rows.append(row)

    df = pd.DataFrame(rows)
    pd.set_option("display.width", 220)
    cols = ["detector", "deployed", "cum_pct", "maxdd_pct", "stops", "trips", "fees",
            "range_coverage_pct", "trend_exposure_pct"] + [f"y{y}" for y in range(2020, 2027)]
    print("\n=== 区间检测器回测（BTC 2020-2026，名义口径；y*=各年累计%） ===")
    print(df[cols].to_string(index=False))
    out = os.path.join(ROOT, "output", "backtest_range_detector.csv")
    df.to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")

    print("\n注: 名义 1 万基准；实盘口径约 x6（2400名义/400余额）。")


if __name__ == "__main__":
    main()
