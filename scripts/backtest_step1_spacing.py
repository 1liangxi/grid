"""Step 1: grid spacing (levels) sweep on the D4 range detector, BTC 2020-2026.

Same conditions for everyone:
  - market: BTCUSDT perp 1m
  - period: 2020-01-01 -> 2026-08-13
  - notional basis: 10,000 (our grid CAP = 10,000; author model bal_coin=2,500
    -> notional = 2,500 x 5 x 0.8 = 10,000)
  - fees: maker 0.01% / taker 0.04%, funding baseline 0.00125%/h

Our side: D4 detector (rng72 in [0.03,0.06] and er24<0.30 at week start)
  + cooldown 1 week + 5% distance recovery + lockdown 6 + disaster 6%
  + adaptive width 2-6%; levels swept {12,16,20,24,28}.
Author side: documented grid-fleet model (24 levels, +-2.4%, 5x/80%,
  recenter on band break, inventory cap 12, no stop).

Usage:
  python scripts/backtest_step1_spacing.py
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

from backtest_fleet_ab import build_our_weeks, run_author_coin  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS  # noqa: E402
from regime_research import build_features  # noqa: E402

CN_TZ = "Asia/Shanghai"
DB_PATH = os.path.join(ROOT, "data", "market.db")
START_MS = 1_577_836_800_000  # 2020-01-01 UTC
CAP = 10_000.0
COOL_WEEKS = 1
NEED_DIST = 0.05
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
LEVELS_SWEEP = (12, 16, 18, 20, 24, 28)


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


def apply_overlay(weeks: pd.DataFrame, deploy: np.ndarray) -> tuple[np.ndarray, int]:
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


def d4_deploy(weeks: pd.DataFrame) -> np.ndarray:
    return (
        (weeks["rng72"].to_numpy() >= 0.03)
        & (weeks["rng72"].to_numpy() <= 0.06)
        & (weeks["er24"].to_numpy() < 0.30)
    )


def our_stats(weeks: pd.DataFrame, deploy: np.ndarray, stops: int) -> dict:
    ret = weeks["ret"].where(deploy, 0.0)
    cum = float((1 + ret).prod() - 1) * 100
    eq = (1 + ret).cumprod()
    dd = -float(((eq / eq.cummax()) - 1).min()) * 100
    yrs = {}
    for y, g in weeks.groupby("year"):
        r = g["ret"].where(deploy[g.index], 0.0)
        yrs[y] = round(float((1 + r).prod() - 1) * 100, 2)
    return {
        "deployed": int(deploy.sum()),
        "cum_pct": round(cum, 2),
        "maxdd_pct": round(dd, 2),
        "stops": stops,
        "trips": int(weeks.loc[deploy, "trips"].sum()),
        "fees": round(float(weeks.loc[deploy, "fees"].sum()), 0),
        "years": yrs,
    }


def run_author(period_label: str, df1m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> dict:
    sub = df1m[(df1m["ts_utc"] >= start) & (df1m["ts_utc"] < end)].reset_index(drop=True)
    r = run_author_coin(
        sub["open"].to_numpy(float),
        sub["high"].to_numpy(float),
        sub["low"].to_numpy(float),
        sub["close"].to_numpy(float),
        (sub["ts_utc"].astype("int64").to_numpy() // 10**6),
        CAP / 4.0,  # notional = bal x 5 x 0.8 = 10,000
        maker_fee=0.0001,
        taker_fee=0.0004,
        hourly_funding=FUNDING,
    )
    eq = CAP + np.cumsum(r["pnl"])
    peak = np.maximum.accumulate(eq)
    dd_notional = -float(np.min((eq - peak) / peak)) * 100
    return {
        "label": f"作者文档版 {period_label}",
        "net_usd": round(r["net_pnl"], 0),
        "cum_pct_notional": round(r["net_pnl"] / CAP * 100, 2),
        "maxdd_pct_notional": round(dd_notional, 2),
        "closes": r["closes"],
        "anchors": r["anchors"],
    }


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m (2020-2026) ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)

    rows = []
    for nl in LEVELS_SWEEP:
        print(f"building weekly table levels={nl} ...", flush=True)
        weeks = build_our_weeks(df1m, f, rp_fixed=None, n_levels=nl, capital=CAP)
        deploy, stops = apply_overlay(weeks, d4_deploy(weeks))
        st = our_stats(weeks, deploy, stops)
        rows.append({"levels": nl, **st})
        print(
            f"  L{nl}: cum={st['cum_pct']:+.2f}% dd={st['maxdd_pct']:.2f}% "
            f"deployed={st['deployed']} stops={stops} trips={st['trips']} "
            f"yrs={ {k: v for k, v in st['years'].items()} }",
            flush=True,
        )

    # author model on the same full window + the 12-day screenshot window
    print("running author model (same window + 12-day window) ...", flush=True)
    full = run_author("2020-2026", df1m, pd.Timestamp("2020-01-01", tz="UTC"),
                      pd.Timestamp("2026-08-13", tz="UTC"))
    win = run_author("2026-08-01~12", df1m, pd.Timestamp("2026-08-01", tz="UTC"),
                     pd.Timestamp("2026-08-12", tz="UTC"))

    print("\n=== 第一步：格距扫描（D4 检测器，BTC 2020-2026，名义 1 万） ===")
    print(f"{'层数':>4} {'格距%(估)':>9} {'部署周':>6} {'累计%':>8} {'回撤%':>7} {'止损':>4} {'往返':>7} {'手续费$':>8}")
    for r in rows:
        avg_width = 0.04  # 自适应宽度 2-6% 的平均
        spacing = avg_width / (r["levels"] - 1) * 100
        print(
            f"{r['levels']:>4} {spacing:>9.3f} {r['deployed']:>6} {r['cum_pct']:>8.2f} "
            f"{r['maxdd_pct']:>7.2f} {r['stops']:>4} {r['trips']:>7} {r['fees']:>8.0f}"
        )

    print("\n=== 作者文档版对照（同市场/同时间/同名义 1 万） ===")
    for r in (full, win):
        print(
            f"{r['label']}: 净利 ${r['net_usd']:,.0f} | 名义收益 {r['cum_pct_notional']:+.2f}% "
            f"| 名义回撤 {r['maxdd_pct_notional']:.2f}% | 平仓 {r['closes']:,} 次 | 重锚 {r['anchors']}"
        )

    out = os.path.join(ROOT, "output", "backtest_step1_spacing.csv")
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
