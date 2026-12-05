"""Step 2: intra-week emergency exit on top of Step 1 (10 levels, D4 detector).

Weekly detector (D4) decides deploy; within a deployed week, at each daily
boundary (00:00 CN, causal last-completed-1h-bar) an emergency signal can
flatten the whole grid immediately. No intra-week re-entry: re-deploy follows
the weekly cadence + cooldown(1w) + 5% distance recovery.

Emergency signals tested (evaluated from day 1 = Tuesday 00:00 CN):
  E0  none (Step 1 baseline)
  E1  previous day's close broke the current grid band
  E2  24h efficiency ratio >= 0.40
  E3  ADX14 >= 35
  E4  E1 or E2

Same conditions as Step 1: BTC 2020-2026, notional 10,000, maker 0.01% /
taker 0.04%, funding baseline, lockdown 6, disaster 6%, adaptive width 2-6%.

Usage:
  python scripts/backtest_step2_emergency.py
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
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

CN_TZ = "Asia/Shanghai"
DB_PATH = os.path.join(ROOT, "data", "market.db")
START_MS = 1_577_836_800_000
CAP = 10_000.0
LEVELS = 10
LOCK = 6
DISASTER = 0.06
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
COOL_WEEKS = 1
NEED_DIST = 0.05
WIDTH_MIN, WIDTH_MAX = 0.02, 0.06
VARIANTS = ("E0", "E1", "E2", "E3", "E4")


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
    return (
        (weeks["rng72"].to_numpy() >= 0.03)
        & (weeks["rng72"].to_numpy() <= 0.06)
        & (weeks["er24"].to_numpy() < 0.30)
    )


def apply_overlay(weeks: pd.DataFrame, raw: np.ndarray, stopped: np.ndarray) -> tuple[np.ndarray, int]:
    out = np.zeros(len(weeks), dtype=bool)
    last_stop_i = -10**9
    last_stop_close = None
    n_stops = 0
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
                n_stops += 1
        prev_close = row.week_close
    return out, n_stops


def stats(weeks: pd.DataFrame, deploy: np.ndarray, stops: int, rets: pd.Series | None = None,
          trips: pd.Series | None = None) -> dict:
    ret = (rets if rets is not None else weeks["ret"]).where(deploy, 0.0)
    cum = float((1 + ret).prod() - 1) * 100
    eq = (1 + ret).cumprod()
    dd = -float(((eq / eq.cummax()) - 1).min()) * 100
    yrs = {}
    for y, g in weeks.groupby("year"):
        r = g["ret"].where(deploy[g.index], 0.0)
        yrs[y] = round(float((1 + r).prod() - 1) * 100, 2)
    return {
        "cum_pct": round(cum, 2),
        "maxdd_pct": round(dd, 2),
        "deployed": int(deploy.sum()),
        "stops": stops,
        "trips": int((trips if trips is not None else weeks["trips"]).loc[deploy].sum()),
        "years": yrs,
    }


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m (2020-2026) ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    print("building weekly table (10 levels) ...", flush=True)
    weeks = build_our_weeks(df1m, f, rp_fixed=None, n_levels=LEVELS, capital=CAP)
    raw = d4_deploy(weeks)

    # daily helper series (CN calendar days)
    d = df1m.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    dcn = d.index.tz_convert(CN_TZ)
    daily_close = d["close"]
    er_by_ts = f["er24"]
    adx_by_ts = f["adx14"]
    rng_by_ts = f["rng72"]
    cn_day_close = df1m.groupby(df1m["ts_cn"].dt.date)["close"].last()

    def feat_at(boundary_cn: pd.Timestamp) -> tuple[float, float]:
        b = boundary_cn.tz_convert("UTC")
        return float(er_by_ts.asof(b)), float(adx_by_ts.asof(b))

    def prev_day_close(boundary_cn: pd.Timestamp) -> float:
        return float(cn_day_close[boundary_cn.date() - timedelta(days=1)])

    def emergency_day(i: int, variant: str) -> pd.Timestamp | None:
        ws = weeks["week_start"].iloc[i]
        w = float(np.clip(rng_by_ts.asof(ws.tz_convert("UTC")), WIDTH_MIN, WIDTH_MAX))
        o = float(df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(minutes=1))]["open"].iloc[0])
        lower, upper = o * (1 - w / 2), o * (1 + w / 2)
        for dday in range(1, 7):
            boundary = ws + timedelta(days=dday)
            er, adx = feat_at(boundary)
            hit = False
            if variant == "E1":
                pc = prev_day_close(boundary)
                hit = pc < lower or pc > upper
            elif variant == "E2":
                hit = er >= 0.40
            elif variant == "E3":
                hit = adx >= 35
            elif variant == "E4":
                pc = prev_day_close(boundary)
                hit = (pc < lower or pc > upper) or er >= 0.40
            if hit:
                return boundary
        return None

    results = {}
    for variant in VARIANTS:
        rets = weeks["ret"].copy()
        trips = weeks["trips"].copy()
        stopped = weeks["stopped"].to_numpy().copy()
        em_exits = 0
        for i in np.where(raw)[0]:
            if variant == "E0":
                continue
            eday = emergency_day(int(i), variant)
            if eday is None:
                continue
            ws = weeks["week_start"].iloc[int(i)]
            sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < eday)]
            if len(sub) < 100:
                continue
            res = run_neutral_lockdown(
                to_arrays(sub),
                CAP, LEVELS,
                float(np.clip(rng_by_ts.asof(ws.tz_convert("UTC")), WIDTH_MIN, WIDTH_MAX)),
                MAKER_FEE, TAKER_FEE, FUNDING,
                stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
                lock_levels=LOCK, disaster_buffer=DISASTER,
            )
            rets.iloc[int(i)] = res["net_pnl_pct"] / 100.0
            trips.iloc[int(i)] = res["round_trips"]
            stopped[int(i)] = True  # emergency exit counts as a stop
            em_exits += 1
        deploy, n_stops = apply_overlay(weeks, raw, stopped)
        st = stats(weeks, deploy, n_stops, rets=rets, trips=trips)
        st["em_exits"] = em_exits
        results[variant] = st
        print(
            f"{variant}: cum={st['cum_pct']:+.2f}% dd={st['maxdd_pct']:.2f}% "
            f"deployed={st['deployed']} stops={n_stops} em_exits={em_exits} "
            f"trips={st['trips']} yrs={ {k: v for k, v in st['years'].items()} }",
            flush=True,
        )

    print("\n=== Step 2：区间内紧急撤退（10 层，BTC 2020-2026，名义 1 万） ===")
    print(f"{'变体':<6}{'紧急退出':>8}{'累计%':>9}{'回撤%':>8}{'部署周':>7}{'止损':>5}")
    for v in VARIANTS:
        r = results[v]
        print(
            f"{v:<6}{r['em_exits']:>8}{r['cum_pct']:>9.2f}{r['maxdd_pct']:>8.2f}"
            f"{r['deployed']:>7}{r['stops']:>5}"
        )
    print("\n各年累计%（E0 vs E1..E4）:")
    print(f"{'年':<5}" + "".join(f"{v:>10}" for v in VARIANTS))
    for y in range(2020, 2027):
        print(f"{y:<5}" + "".join(f"{results[v]['years'].get(y, 0):>10.2f}" for v in VARIANTS))

    rows = pd.DataFrame(
        [
            {"variant": v, **{k: results[v][k] for k in ("em_exits", "cum_pct", "maxdd_pct", "deployed", "stops")}}
            for v in VARIANTS
        ]
    )
    out = os.path.join(ROOT, "output", "backtest_step2_emergency.csv")
    rows.to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
