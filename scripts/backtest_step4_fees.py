"""Step 4: fee sensitivity for the D4 strategy (BTC only, range-only).

Question: how much is a venue with lower fees worth? Sodex (maker 0.01% /
taker 0.04%) is the current venue; Lighter is 0-fee. Intermediate "half" is
included for the curve.

Also checks whether the optimal grid density shifts at 0 fees (thinner grids
become more viable without fee drag).

Protocol: D4 detector fixed (final from Step 3), 10 levels (unless swept),
cooldown 1w + 5% dist, lock6, disaster6%, adaptive width 2-6%, BTC 2020-2026,
notional 10,000. Blind window = 2023-2026 (same as walk-forward, config frozen).

Usage:
  python scripts/backtest_step4_fees.py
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

SCENARIOS = {
    "Sodex 0.01/0.04": (0.0001, 0.0004),
    "半费 0.005/0.02": (0.00005, 0.0002),
    "Lighter 0/0": (0.0, 0.0),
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
        "fees_usd": round(float(weeks.loc[dep, "fees"].sum()), 0),
        "trips": int(weeks.loc[dep, "trips"].sum()),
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

    print("\n=== 费率敏感性（D4 定稿配置，L10，BTC 2020-2026） ===")
    rows = []
    for label, (mk, tk) in SCENARIOS.items():
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP,
                            maker_fee=mk, taker_fee=tk)
        dep = d4_deploy(w)
        s = stats(w, dep)
        rows.append({"venue": label, **s})
        print(
            f"{label:<18}: 全样本 {s['cum_pct']:+.2f}% | 盲测2023-26 {s['blind_cum_pct']:+.2f}% "
            f"| DD {s['maxdd_pct']:.2f}% | 手续费 ${s['fees_usd']:,.0f} | trips {s['trips']}",
            flush=True,
        )

    print("\n=== Lighter 0 费率下的层数重扫（薄格距在 0 费率下是否变优） ===")
    for nl in (8, 10, 12, 16):
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=nl, capital=CAP,
                            maker_fee=0.0, taker_fee=0.0)
        dep = d4_deploy(w)
        s = stats(w, dep)
        print(
            f"L{nl:<3}: 全样本 {s['cum_pct']:+.2f}% | 盲测2023-26 {s['blind_cum_pct']:+.2f}% "
            f"| DD {s['maxdd_pct']:.2f}%",
            flush=True,
        )

    out = os.path.join(ROOT, "output", "backtest_step4_fees.csv")
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
