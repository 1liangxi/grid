"""Step 5: volatility-percentile adaptive grid width (BTC only, range-only).

Baseline W0: width = clip(rng72, 2%, 6%) at week start (current).
Variants:
  W1 clip [3%, 8%]                  - wider static band (control)
  W2 percentile q=0.60, 26w         - width = 60th pct of trailing 26w rng72
  W3 percentile q=0.70, 26w
  W4 percentile q=0.70, 52w

Detector stays D4 (rng72 in [0.03,0.06] & er24<0.30) - one variable at a time.
Everything else identical: 10 levels, lock6, disaster6%, cooldown1w+5% dist,
BTC 2020-2026, notional 10,000. Blind window 2023-2026.

Usage:
  python scripts/backtest_step5_width.py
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

from backtest_fleet_ab import build_our_weeks  # noqa: E402
from regime_research import build_features  # noqa: E402

CN_TZ = "Asia/Shanghai"
DB_PATH = os.path.join(ROOT, "data", "market.db")
START_MS = 1_577_836_800_000
CAP = 10_000.0
COOL_WEEKS = 1
NEED_DIST = 0.05

VARIANTS = {
    "W0 clip2-6": dict(width_mode="clip", width_lo=0.02, width_hi=0.06),
    "W1 clip3-8": dict(width_mode="clip", width_lo=0.03, width_hi=0.08),
    "W2 pct60-26w": dict(width_mode="pct", width_pct_q=0.60, width_pct_n=26, width_lo=0.02, width_hi=0.08),
    "W3 pct70-26w": dict(width_mode="pct", width_pct_q=0.70, width_pct_n=26, width_lo=0.02, width_hi=0.08),
    "W4 pct70-52w": dict(width_mode="pct", width_pct_q=0.70, width_pct_n=52, width_lo=0.02, width_hi=0.08),
}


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


def d4_deploy(weeks: pd.DataFrame) -> np.ndarray:
    raw = (
        (weeks["rng72"].to_numpy() >= 0.03)
        & (weeks["rng72"].to_numpy() <= 0.06)
        & (weeks["er24"].to_numpy() < 0.30)
    )
    out = np.zeros(len(weeks), dtype=bool)
    last_stop_i = -10**9
    last_stop_close = None
    stopped = weeks["stopped"].to_numpy()
    prev_close: float | None = None
    for i, row in enumerate(weeks.itertuples()):
        ok = bool(raw[i])
        if COOL_WEEKS and i - last_stop_i <= COOL_WEEKS:
            ok = False
        if ok and last_stop_close is not None and prev_close is not None:
            if abs(prev_close / last_stop_close - 1) < NEED_DIST:
                ok = False
        if ok:
            out[i] = True
            if stopped[i]:
                last_stop_i = i
                last_stop_close = row.week_close
        prev_close = row.week_close
    return out


def stats(weeks: pd.DataFrame, dep: np.ndarray) -> dict:
    ret = np.where(dep, weeks["ret"].to_numpy(), 0.0)
    eq = np.cumprod(1 + ret)
    cum = float(eq[-1] - 1) * 100
    peak = np.maximum.accumulate(eq)
    dd = -float(np.min((eq - peak) / peak)) * 100
    yrs = {}
    for y in range(2020, 2027):
        m = weeks["year"].to_numpy() == y
        if not m.any():
            continue
        r = np.where(m & dep, weeks["ret"].to_numpy(), 0.0)
        r = r[m]
        yrs[y] = round(float((1 + r).prod() - 1) * 100, 2)
    blind = 1.0
    for y in (2023, 2024, 2025, 2026):
        m = weeks["year"].to_numpy() == y
        r = np.where(m & dep, weeks["ret"].to_numpy(), 0.0)
        r = r[m]
        blind *= 1 + float((1 + r).prod() - 1)
    return {
        "cum_pct": round(cum, 2),
        "blind_cum_pct": round((blind - 1) * 100, 2),
        "maxdd_pct": round(dd, 2),
        "deployed": int(dep.sum()),
        "avg_width": round(float(weeks.loc[dep, "rp"].mean() * 100), 2),
        "years": yrs,
    }


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)

    print("\n=== 波动率分位自适应宽度（D4 定稿，L10，BTC 2020-2026） ===")
    rows = []
    for label, kw in VARIANTS.items():
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP, **kw)
        dep = d4_deploy(w)
        s = stats(w, dep)
        rows.append({"variant": label, **s})
        print(
            f"{label:<12}: 全样本 {s['cum_pct']:+.2f}% | 盲测23-26 {s['blind_cum_pct']:+.2f}% "
            f"| DD {s['maxdd_pct']:.2f}% | 均宽 {s['avg_width']:.2f}% | 部署 {s['deployed']}",
            flush=True,
        )
    print("\n各年累计%:")
    print(f"{'变体':<12}" + "".join(f"{y:>8}" for y in range(2020, 2027)))
    for r in rows:
        print(f"{r['variant']:<12}" + "".join(f"{r['years'].get(y, 0):>8.2f}" for y in range(2020, 2027)))

    out = os.path.join(ROOT, "output", "backtest_step5_width.csv")
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
