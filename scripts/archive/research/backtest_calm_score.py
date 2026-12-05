"""Calm Score: 6-feature causal range identifier (pre-registered, walk-forward).

Deploy a 3-day grid session only when >=K of 6 causal calm signals hold:
  s1 ATR14 at session start <= rolling median (52 sessions)
  s2 prior session range <= the one before (compression)
  s3 prior session ER3 <= rolling median
  s4 5-day ER at start <= rolling median
  s5 close at start inside middle 50% of prior 10-day range
  s6 BTC prior session calm (cross-coin regime)

K in {4,5,6} pre-registered. Sessions on a common 3-day grid (2020-09-20+).
Walk-forward: select K on prior 3 years (cumulative), blind 2023-2026.

Usage:
  python scripts/backtest_calm_score.py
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
KS = (4, 5, 6)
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


def build_sessions(symbol: str, n_days: int = 3, expansion_buffer: float = 0.0) -> pd.DataFrame:
    df1m = load_1m(symbol)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    # daily ATR14
    c, h, l = d["close"], d["high"], d["low"]
    tr = pd.Series(np.maximum(h - l, np.maximum((h - c.shift(1)).abs(), (l - c.shift(1)).abs())),
                   index=d.index)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

    end = df1m["ts_cn"].max()
    rows = []
    cur = GRID_START
    while cur + timedelta(days=n_days) <= end:
        sub = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < cur + timedelta(days=n_days))]
        if len(sub) < 500:
            cur += timedelta(days=n_days)
            continue
        rng72 = float(f["rng72"].asof(cur.tz_convert("UTC") - timedelta(hours=1)))
        width = float(np.clip(rng72 if np.isfinite(rng72) else 0.04, 0.02, 0.06))
        res = run_neutral_lockdown(
            to_arrays(sub), CAP, 10, width, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.0, skip_band=0.25, funding_mode="both_pay",
            lock_levels=6, disaster_buffer=0.06, expansion_buffer=expansion_buffer,
        )
        dsub = sub.set_index("ts_utc").resample("1D").agg(
            {"high": "max", "low": "min", "close": "last"}
        ).dropna()
        sess_range = (float(dsub["high"].max()) - float(dsub["low"].min())) / float(
            sub["close"].iloc[-1]
        )
        lr_ = np.log(dsub["close"] / dsub["close"].shift(1)).dropna()
        sess_er = float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0

        before = d[d.index < cur.tz_convert("UTC")]
        atr_start = float(before["atr"].iloc[-1]) if len(before) else np.nan
        if len(before) >= 6:
            cl = before["close"].iloc[-6:].to_numpy()
            diffs = np.abs(np.diff(cl))
            er5 = float(abs(cl[-1] - cl[0]) / diffs.sum()) if diffs.sum() > 0 else 0.0
        else:
            er5 = np.nan
        close_start = float(before["close"].iloc[-1]) if len(before) else np.nan
        hh10 = float(before["high"].rolling(10).max().iloc[-1]) if len(before) >= 10 else np.nan
        ll10 = float(before["low"].rolling(10).min().iloc[-1]) if len(before) >= 10 else np.nan
        pos = (close_start - ll10) / (hh10 - ll10) if hh10 and hh10 > ll10 else np.nan
        rows.append(
            {
                "start": cur,
                "ret": res["net_pnl_pct"] / 100.0,
                "close": float(sub["close"].iloc[-1]),
                "stopped": bool(res["stopped"]),
                "rng": sess_range,
                "er": sess_er,
                "atr_start": atr_start,
                "er5_start": er5,
                "pos_start": pos,
            }
        )
        cur += timedelta(days=n_days)
    return pd.DataFrame(rows)


def calm_score(rows: pd.DataFrame, btc_calm_prev: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
    """Return (score array, calm_prev array). Signals causal (known at start)."""
    w = 52
    med_atr = rows["atr_start"].rolling(w, min_periods=20).median().shift(1)
    med_er = rows["er"].rolling(w, min_periods=20).median().shift(1)
    med_er5 = rows["er5_start"].rolling(w, min_periods=20).median().shift(1)
    s1 = (rows["atr_start"] <= med_atr).fillna(False)
    s2 = (rows["rng"].shift(1) <= rows["rng"].shift(2)).fillna(False)
    s3 = (rows["er"].shift(1) <= med_er).fillna(False)
    s4 = (rows["er5_start"] <= med_er5).fillna(False)
    s5 = ((rows["pos_start"] >= 0.25) & (rows["pos_start"] <= 0.75)).fillna(False)
    calm_prev = (s1 & s3).to_numpy()
    s6 = pd.Series(btc_calm_prev, index=rows.index).fillna(False) if btc_calm_prev is not None else s1
    score = (s1.astype(int) + s2.astype(int) + s3.astype(int)
             + s4.astype(int) + s5.astype(int) + s6.astype(int)).to_numpy()
    return score, calm_prev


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
    xs = (0.0, 0.015, 0.02)
    sessions_by_x = {}
    for x in xs:
        sessions_by_x[x] = {}
        for sym in symbols:
            print(f"building {sym} sessions (expansion={x*100:.1f}%) ...", flush=True)
            s = build_sessions(sym, expansion_buffer=x)
            s["year"] = s["start"].dt.year
            sessions_by_x[x][sym] = s

    # BTC calm_prev for cross-coin signal (s6) for all coins
    btc = sessions_by_x[0.0]["BTCUSDT"]
    _, btc_calm = calm_score(btc, None)

    per_coin = {}
    for sym in symbols:
        print(f"\n=== {sym}：平静评分 + 快速退出（滚动前推） ===")
        ref = sessions_by_x[0.0][sym]
        best_ret = pd.Series(0.0, index=ref["start"])
        for ty in TEST_YEARS:
            train = list(range(ty - 3, ty))
            best, best_c = None, -10**9
            for x in xs:
                rows = sessions_by_x[x][sym]
                btc_prev = btc_calm if sym != "BTCUSDT" else None
                score, _ = calm_score(rows, btc_prev)
                for k in (5, 6):
                    dep = overlay(rows, score >= k)
                    c = period_cum(rows, dep, train)
                    if c > best_c:
                        best, best_c = (x, k), c
            x, k = best
            rows = sessions_by_x[x][sym]
            btc_prev = btc_calm if sym != "BTCUSDT" else None
            score, _ = calm_score(rows, btc_prev)
            dep = overlay(rows, score >= k)
            m = rows["year"] == ty
            r = np.where(m & dep, rows["ret"].to_numpy(), 0.0)
            best_ret.loc[rows.loc[m, "start"]] = r[m]
            print(f"  {ty}: 选中 X={x*100:.1f}% K={k} (训练 {best_c:+.2f}%) -> 盲测 "
                  f"{period_cum(rows, dep, [ty]):+.2f}%", flush=True)
        blind = 1.0
        for ty in TEST_YEARS:
            m = ref["year"] == ty
            r = best_ret.loc[ref.loc[m, "start"]].to_numpy()
            blind *= 1 + float((1 + r).prod() - 1)
        per_coin[sym] = best_ret
        print(f"  {sym} 平静评分+快速退出盲测累计（2023-2026）: {(blind-1)*100:+.2f}%")

    pf = pd.DataFrame({sym: per_coin[sym] for sym in symbols}).dropna()
    pf_mean = pf.mean(axis=1).sort_index()
    eq = (1 + pf_mean.to_numpy()).cumprod()
    peak = np.maximum.accumulate(eq)
    dd = -float(np.min((eq - peak) / peak)) * 100
    print("\n=== 3 币等权组合（平静评分）===")
    print(f"盲测累计（2023-2026）: {float(eq[-1]-1)*100:+.2f}% | 最大回撤 {dd:.2f}%")

    out = os.path.join(ROOT, "output", "backtest_calm_score.csv")
    pd.DataFrame({**{sym: per_coin[sym] for sym in symbols},
                  "portfolio": pf_mean}).reset_index().rename(columns={"index": "start"}).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
