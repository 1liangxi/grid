"""Deferred deployment + in-session calm confirmation (new direction).

Instead of predicting "the next 3 days are calm" at session start, wait for
the market to self-confirm: observe the first `confirm_len` days of each 3-day
session; if the elapsed window is calm (range/ER below their own rolling
medians, causal), deploy the grid for the REMAINING days. Non-calm sessions
are skipped before deployment.

Pre-registered candidates: confirm_len in {1.0, 1.5} days.
Walk-forward per coin: select on prior 3 years (cumulative), blind 2023-2026.

Usage:
  python scripts/backtest_deferred_confirm.py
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

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
GRID_START = pd.Timestamp("2020-09-20 00:00", tz="Asia/Shanghai")
SESSION_DAYS = 3
CONFIRM_LENS = (1.0, 1.5)
TEST_YEARS = (2023, 2024, 2025, 2026)


def load_1m(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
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


def build_confirm_sessions(df1m: pd.DataFrame, f: pd.DataFrame, confirm_len: float) -> pd.DataFrame:
    conf_ms = int(confirm_len * 86_400_000)
    rows = []
    cur = GRID_START
    end = df1m["ts_cn"].max()
    while cur + timedelta(days=SESSION_DAYS) <= end:
        conf_end = cur + timedelta(milliseconds=conf_ms)
        conf = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < conf_end)]
        if len(conf) < 300:
            cur += timedelta(days=SESSION_DAYS)
            continue
        last_close = float(conf["close"].iloc[-1])
        conf_rng = (float(conf["high"].max()) - float(conf["low"].min())) / last_close
        cl = conf["close"].to_numpy()
        diffs = np.abs(np.diff(cl))
        conf_er = float(abs(cl[-1] - cl[0]) / diffs.sum()) if diffs.sum() > 0 else 0.0
        rows.append(
            {
                "start": cur,
                "conf_end": conf_end,
                "conf_rng": conf_rng,
                "conf_er": conf_er,
                "last_close": last_close,
                "sess_close": float(df1m[(df1m["ts_cn"] >= cur)
                                        & (df1m["ts_cn"] < cur + timedelta(days=SESSION_DAYS))]
                                    ["close"].iloc[-1]),
            }
        )
        cur += timedelta(days=SESSION_DAYS)
    return pd.DataFrame(rows)


def trading_ret(df1m: pd.DataFrame, f: pd.DataFrame,
                start: pd.Timestamp, conf_end: pd.Timestamp) -> dict:
    sub = df1m[(df1m["ts_cn"] >= conf_end) & (df1m["ts_cn"] < start + timedelta(days=SESSION_DAYS))]
    if len(sub) < 200:
        return {"ret": 0.0, "close": float(df1m["close"].iloc[-1]), "stopped": False}
    rng72 = float(f["rng72"].asof(conf_end.tz_convert("UTC") - timedelta(hours=1)))
    width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, 0.02, 0.06))
    res = run_neutral_lockdown(
        to_arrays(sub), CAP, 10, width, MAKER_FEE, TAKER_FEE, FUNDING,
        stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
        lock_levels=6, disaster_buffer=0.06,
    )
    return {"ret": res["net_pnl_pct"] / 100.0,
            "close": float(sub["close"].iloc[-1]), "stopped": bool(res["stopped"])}


def overlay(rows: pd.DataFrame, raw: np.ndarray) -> np.ndarray:
    out = np.zeros(len(rows), dtype=bool)
    last_stop = -10**9
    stop_close = None
    prev = None
    stopped = rows["stopped"].to_numpy()
    for i, row in enumerate(rows.itertuples()):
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
                stop_close = row.close
        prev = row.close
    return out


def period_cum(rows: pd.DataFrame, dep: np.ndarray, years) -> float:
    m = np.isin(rows["start"].dt.year, years)
    r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)[m]
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    results = {}
    for sym in symbols:
        df1m = load_1m(sym)
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}
        ).dropna()
        f = build_features(h1)
        print(f"\n=== {sym}：延迟部署 + 会话内确认 ===")
        per_len = {}
        for cl in CONFIRM_LENS:
            base = build_confirm_sessions(df1m, f, cl)
            w = 52
            med_rng = base["conf_rng"].rolling(w, min_periods=20).median().shift(1)
            med_er = base["conf_er"].rolling(w, min_periods=20).median().shift(1)
            calm = ((base["conf_rng"] <= med_rng) & (base["conf_er"] <= med_er)).fillna(False)
            rets = []
            stops = []
            deployed = []
            for i, row in base.iterrows():
                if calm.iloc[i]:
                    r = trading_ret(df1m, f, row["start"], row["conf_end"])
                    rets.append(r["ret"])
                    stops.append(r["stopped"])
                    deployed.append(True)
                else:
                    rets.append(0.0)
                    stops.append(False)
                    deployed.append(False)
            base["ret"] = rets
            base["close"] = base["sess_close"]
            base["stopped"] = stops
            base["deployed"] = deployed
            base["year"] = base["start"].dt.year
            per_len[cl] = base
        # walk-forward over confirm_len
        best_ret = pd.Series(0.0, index=per_len[1.0]["start"])
        for ty in TEST_YEARS:
            train = list(range(ty - 3, ty))
            best, best_c = None, -10**9
            for cl in CONFIRM_LENS:
                rows = per_len[cl]
                dep = overlay(rows, rows["deployed"].to_numpy())
                c = period_cum(rows, dep, train)
                if c > best_c:
                    best, best_c = cl, c
            rows = per_len[best]
            dep = overlay(rows, rows["deployed"].to_numpy())
            m = rows["year"] == ty
            r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)
            best_ret.loc[rows.loc[m, "start"]] = r[m]
            print(f"  {ty}: 选中 确认{best}天 (训练 {best_c:+.2f}%) -> 盲测 "
                  f"{period_cum(rows, dep, [ty]):+.2f}%", flush=True)
        blind = 1.0
        for ty in TEST_YEARS:
            m = per_len[1.0]["year"] == ty
            r = best_ret.loc[per_len[1.0].loc[m, "start"]].to_numpy()
            blind *= 1 + float((1 + r).prod() - 1)
        results[sym] = best_ret
        print(f"  {sym} 盲测累计（2023-2026）: {(blind-1)*100:+.2f}%")

    pf = pd.DataFrame({sym: results[sym] for sym in symbols}).dropna()
    pf_mean = pf.mean(axis=1).sort_index()
    eq = (1 + pf_mean.to_numpy()).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = -float(np.min((eq - peak) / peak)) * 100
    print(f"\n=== 3 币等权组合 === 盲测累计 {float(eq[-1]-1)*100:+.2f}% | 回撤 {dd:.2f}%")
    out = os.path.join(ROOT, "output", "backtest_deferred_confirm.csv")
    pd.DataFrame({**{sym: results[sym] for sym in symbols},
                  "portfolio": pf_mean}).reset_index().rename(columns={"index": "start"}).to_csv(out, index=False)
    print(f"saved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
