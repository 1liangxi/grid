"""Anti-overfit validation: walk-forward selection + cross-market transfer.

1) BTC walk-forward: for each test year Y in {2023..2026}, select the best
   config (levels x detector) using ONLY the prior 3 years, then evaluate on
   year Y (blind). Selection criterion: training cumulative notional return.
2) Cross-market: the FROZEN config (10 levels + D4 + cool1 + dist5%) applied
   unchanged to ETH and SOL (2020-2026).
3) Reports which config was chosen per year (selection stability) and the
   in-sample vs walk-forward gap (overfit haircut).

Config grid (small, to limit degrees of freedom):
  levels: {8, 10, 12}
  detector: D4 rng72 band x er24 threshold:
    a: [0.03,0.06] er24<0.30
    b: [0.02,0.07] er24<0.30
    c: [0.03,0.06] er24<0.25
    d: [0.02,0.07] er24<0.25
  risk overlay fixed: cooldown 1 week + 5% distance (pre-selected earlier)

Usage:
  python scripts/backtest_walkforward.py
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
LEVELS = (8, 10, 12)
DETECTORS = {
    "D4a": {"rng_lo": 0.03, "rng_hi": 0.06, "er_thr": 0.30},
    "D4b": {"rng_lo": 0.02, "rng_hi": 0.07, "er_thr": 0.30},
    "D4c": {"rng_lo": 0.03, "rng_hi": 0.06, "er_thr": 0.25},
    "D4d": {"rng_lo": 0.02, "rng_hi": 0.07, "er_thr": 0.25},
}
TRAIN_YEARS = 3
TEST_YEARS = (2023, 2024, 2025, 2026)
FROZEN = {"levels": 10, "det": "D4a"}


def load_1m(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= ? "
        "ORDER BY ts_utc",
        conn,
        params=(symbol, START_MS),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def weekly_tables(df1m: pd.DataFrame, f: pd.DataFrame) -> dict[int, pd.DataFrame]:
    out = {}
    for nl in LEVELS:
        out[nl] = build_our_weeks(df1m, f, rp_fixed=None, n_levels=nl, capital=CAP)
    return out


def deploy_mask(weeks: pd.DataFrame, det: dict, stop_arr: np.ndarray) -> np.ndarray:
    raw = (
        (weeks["rng72"].to_numpy() >= det["rng_lo"])
        & (weeks["rng72"].to_numpy() <= det["rng_hi"])
        & (weeks["er24"].to_numpy() < det["er_thr"])
    )
    out = np.zeros(len(weeks), dtype=bool)
    last_stop_i = -10**9
    last_stop_close = None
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
            if stop_arr[i]:
                last_stop_i = i
                last_stop_close = row.week_close
        prev_close = row.week_close
    return out


def year_cum(weeks: pd.DataFrame, deploy: np.ndarray, year: int) -> float:
    mask = weeks["year"].to_numpy() == year
    ret = weeks["ret"].to_numpy()
    r = np.where(mask, np.where(deploy, ret, 0.0), 0.0)
    r = r[mask]
    return float((1 + r).prod() - 1) * 100


def cum_dd(weeks: pd.DataFrame, deploy: np.ndarray, year_mask: np.ndarray) -> tuple[float, float]:
    ret = np.where(deploy, weeks["ret"].to_numpy(), 0.0)
    ret = ret[year_mask]
    eq = np.cumprod(1 + ret)
    cum = float(eq[-1] - 1) * 100 if len(eq) else 0.0
    peak = np.maximum.accumulate(eq)
    dd = -float(np.min((eq - peak) / peak)) * 100 if len(eq) else 0.0
    return cum, dd


def main() -> None:
    t0 = time.time()
    print("loading data ...", flush=True)
    syms = {"BTCUSDT": load_1m("BTCUSDT"), "ETHUSDT": load_1m("ETHUSDT"), "SOLUSDT": load_1m("SOLUSDT")}
    feats = {}
    for sym, df in syms.items():
        h1 = df.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}
        ).dropna()
        feats[sym] = build_features(h1)
        print(f"  {sym}: {len(df):,} bars", flush=True)

    # ---- BTC weekly tables (levels x detector grid) ----
    print("building BTC weekly tables (levels 8/10/12) ...", flush=True)
    btc_tables = weekly_tables(syms["BTCUSDT"], feats["BTCUSDT"])
    stop_by_nl = {nl: w["stopped"].to_numpy().copy() for nl, w in btc_tables.items()}

    # ---- walk-forward ----
    print("\n=== BTC 滚动前推（训练=过去3年，测试=盲测年） ===")
    wf_rows = []
    oos_cum = 1.0
    for ty in TEST_YEARS:
        train = [y for y in range(ty - TRAIN_YEARS, ty)]
        best = None
        best_cum = -10**9
        for nl in LEVELS:
            w = btc_tables[nl]
            for dname, det in DETECTORS.items():
                dep = deploy_mask(w, det, stop_by_nl[nl])
                tmask = np.isin(w["year"].to_numpy(), train)
                c, _ = cum_dd(w, dep, tmask)
                if c > best_cum:
                    best_cum = c
                    best = (nl, dname)
        # evaluate chosen config on test year (blind)
        nl, dname = best
        w = btc_tables[nl]
        dep = deploy_mask(w, DETECTORS[dname], stop_by_nl[nl])
        oos = year_cum(w, dep, ty)
        oos_cum *= 1 + oos / 100
        wf_rows.append({"test_year": ty, "chosen": f"L{nl}/{dname}", "train_cum": round(best_cum, 2),
                        "oos_cum": round(oos, 2)})
        print(
            f"测试 {ty}（训练 {train[0]}-{train[-1]}）: 选中 L{nl}/{dname} "
            f"(训练 {best_cum:+.2f}%) -> 盲测 {oos:+.2f}%",
            flush=True,
        )
    print(f"\n滚动前推累计（2023-2026 盲测）: {(oos_cum-1)*100:+.2f}%")

    # ---- frozen config in-sample reference (full period) ----
    w10 = btc_tables[10]
    dep10 = deploy_mask(w10, DETECTORS["D4a"], stop_by_nl[10])
    full_cum, full_dd = cum_dd(w10, dep10, np.ones(len(w10), dtype=bool))
    print(f"\n冻结配置（L10/D4a，全样本 2020-2026 样本内）: {full_cum:+.2f}% DD {full_dd:.2f}%")
    print(f"过拟合折扣（样本内 {full_cum:+.2f}% vs 滚动盲测 {(oos_cum-1)*100:+.2f}%）")

    # ---- frozen config per-year (BTC, in-sample view) ----
    print("\n冻结配置 BTC 逐年（样本内参考）:")
    for y in range(2020, 2027):
        print(f"  {y}: {year_cum(w10, dep10, y):+.2f}%")

    # ---- cross-market: frozen config on ETH / SOL ----
    print("\n=== 跨市场验证（冻结配置 L10/D4a，原样运行） ===")
    cm_rows = []
    for sym in ("ETHUSDT", "SOLUSDT"):
        print(f"building {sym} weekly table (10 levels) ...", flush=True)
        w = build_our_weeks(syms[sym], feats[sym], rp_fixed=None, n_levels=10, capital=CAP)
        dep = deploy_mask(w, DETECTORS["D4a"], w["stopped"].to_numpy().copy())
        tot, dd = cum_dd(w, dep, np.ones(len(w), dtype=bool))
        yrs = {y: round(year_cum(w, dep, y), 2) for y in range(2020, 2027) if (w["year"].to_numpy() == y).any()}
        cm_rows.append({"symbol": sym, "cum_pct": round(tot, 2), "maxdd_pct": round(dd, 2),
                        "deployed": int(dep.sum()), "years": yrs})
        print(f"  {sym}: 合计 {tot:+.2f}% DD {dd:.2f}% 部署 {int(dep.sum())} 周 | 逐年 {yrs}")

    # ---- save ----
    out = os.path.join(ROOT, "output", "backtest_walkforward.csv")
    rows = pd.DataFrame(wf_rows)
    rows["oos_cum_total"] = [(oos_cum - 1) * 100] * len(rows)
    rows.to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
