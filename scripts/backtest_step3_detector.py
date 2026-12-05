"""Step 3: range detector optimization (BTC only, range-only strategy).

Baseline D4: rng72 in [0.03,0.06] and er24<0.30 at week start.
Candidates add extra causal confirmations:
  D4+ADX : adx14 < 25
  D4+ER7 : er168 (7-day ER) < 0.30
  D4+PRV : prior complete week ER < 0.35
  D4+POS : price at week start inside middle 60% of trailing 72h range
  D4+ADX+ER7, D4+ADX+PRV : combinations

Evaluation (anti-overfit protocol):
  - walk-forward: test years 2023-2026, select best by training (past 3y)
    cumulative return, blind-test on the year
  - frozen D4 run through the same protocol as the comparison baseline
  - report in-sample full-period stats too (cum / DD / trend exposure /
    range coverage) for mechanism insight

Same grid config everywhere: 10 levels, lock6, disaster6%, adaptive width 2-6%,
cooldown 1 week + 5% distance recovery, BTC 2020-2026, notional 10,000.

Usage:
  python scripts/backtest_step3_detector.py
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
START_MS = 1_577_836_800_000
CAP = 10_000.0
LEVELS = 10
COOL_WEEKS = 1
NEED_DIST = 0.05
TRAIN_YEARS = 3
TEST_YEARS = (2023, 2024, 2025, 2026)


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


def deploy_mask(weeks: pd.DataFrame, det: str) -> np.ndarray:
    rng = weeks["rng72"].to_numpy()
    er24 = weeks["er24"].to_numpy()
    base = (rng >= 0.03) & (rng <= 0.06) & (er24 < 0.30)
    if det == "D4":
        raw = base
    elif det == "D4+ADX":
        raw = base & (weeks["adx14"].to_numpy() < 25)
    elif det == "D4+ER7":
        raw = base & (weeks["er168"].to_numpy() < 0.30)
    elif det == "D4+PRV":
        raw = base & (weeks["er_prev_week"].to_numpy() < 0.35)
    elif det == "D4+POS":
        raw = base & (weeks["pos72"].to_numpy() >= 0.20) & (weeks["pos72"].to_numpy() <= 0.80)
    elif det == "D4+ADX+ER7":
        raw = base & (weeks["adx14"].to_numpy() < 25) & (weeks["er168"].to_numpy() < 0.30)
    elif det == "D4+ADX+PRV":
        raw = base & (weeks["adx14"].to_numpy() < 25) & (weeks["er_prev_week"].to_numpy() < 0.35)
    else:
        raise ValueError(det)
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


def stats_full(weeks: pd.DataFrame, dep: np.ndarray, range_months: set) -> dict:
    ret = np.where(dep, weeks["ret"].to_numpy(), 0.0)
    eq = np.cumprod(1 + ret)
    cum = float(eq[-1] - 1) * 100
    peak = np.maximum.accumulate(eq)
    dd = -float(np.min((eq - peak) / peak)) * 100
    wm = weeks["week_start"].dt.strftime("%Y-%m")
    rng_w = wm.isin(range_months).to_numpy()
    cov = float(dep[rng_w].mean()) if rng_w.any() else 0.0
    exp = float(dep[~rng_w].mean()) if (~rng_w).any() else 0.0
    yrs = {}
    for y, g in weeks.groupby("year"):
        m = np.isin(np.arange(len(weeks)), g.index)
        r = np.where(m & dep, weeks["ret"].to_numpy(), 0.0)
        r = r[m]
        yrs[y] = round(float((1 + r).prod() - 1) * 100, 2)
    return {
        "cum_pct": round(cum, 2),
        "maxdd_pct": round(dd, 2),
        "deployed": int(dep.sum()),
        "range_cov_pct": round(cov * 100, 1),
        "trend_exp_pct": round(exp * 100, 1),
        "years": yrs,
    }


def year_cum(weeks: pd.DataFrame, dep: np.ndarray, year: int) -> float:
    mask = weeks["year"].to_numpy() == year
    r = np.where(mask & dep, weeks["ret"].to_numpy(), 0.0)
    r = r[mask]
    return float((1 + r).prod() - 1) * 100


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    c = h1["close"]
    f["er168"] = (c - c.shift(168)).abs() / c.diff().abs().rolling(168).sum()
    hi72 = h1["high"].rolling(72).max()
    lo72 = h1["low"].rolling(72).min()
    f["pos72"] = (c - lo72) / (hi72 - lo72).replace(0, np.nan)
    print("building weekly table (10 levels) ...", flush=True)
    weeks = build_our_weeks(df1m, f, rp_fixed=None, n_levels=LEVELS, capital=CAP)

    # prior week ER (from daily closes)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    lr = np.log(d["close"] / d["close"].shift(1))
    cn = d.index.tz_convert(CN_TZ)
    ers = []
    for ws in weeks["week_start"]:
        lo = ws - timedelta(days=7)
        mask = (cn >= lo) & (cn < ws)
        sub = lr[mask]
        ers.append(float(abs(sub.sum()) / sub.abs().sum()) if sub.abs().sum() > 0 else 0.5)
    weeks["er_prev_week"] = ers

    gt = pd.read_csv(os.path.join(ROOT, "output", "monthly_regime_btcusdt.csv"))
    q = "\u533a\u95f4"
    range_months = set(gt.loc[gt["type"] == q, "month"])

    detectors = ("D4", "D4+ADX", "D4+ER7", "D4+PRV", "D4+POS", "D4+ADX+ER7", "D4+ADX+PRV")
    dep_by_det = {d: deploy_mask(weeks, d) for d in detectors}
    full = {d: stats_full(weeks, dep_by_det[d], range_months) for d in detectors}

    print("\n=== 检测器候选：全样本 2020-2026（样本内参考） ===")
    print(f"{'检测器':<12}{'累计%':>9}{'回撤%':>8}{'部署周':>7}{'区间覆盖%':>9}{'趋势暴露%':>9}")
    for d in detectors:
        s = full[d]
        print(
            f"{d:<12}{s['cum_pct']:>9.2f}{s['maxdd_pct']:>8.2f}{s['deployed']:>7}"
            f"{s['range_cov_pct']:>9.1f}{s['trend_exp_pct']:>9.1f}"
        )

    print("\n=== 滚动前推（训练=过去3年，盲测） ===")
    wf_rows = []
    oos_best = oos_d4 = 1.0
    for ty in TEST_YEARS:
        train = [y for y in range(ty - TRAIN_YEARS, ty)]
        best_d, best_c = None, -10**9
        for d in detectors:
            dep = dep_by_det[d]
            tm = np.isin(weeks["year"].to_numpy(), train)
            r = np.where(tm & dep, weeks["ret"].to_numpy(), 0.0)
            r = r[tm]
            ctr = float((1 + r).prod() - 1) * 100
            if ctr > best_c:
                best_d, best_c = d, ctr
        oos = year_cum(weeks, dep_by_det[best_d], ty)
        oos4 = year_cum(weeks, dep_by_det["D4"], ty)
        oos_best *= 1 + oos / 100
        oos_d4 *= 1 + oos4 / 100
        wf_rows.append({"test_year": ty, "chosen": best_d, "train_cum": round(best_c, 2),
                        "oos_cum": round(oos, 2), "oos_D4": round(oos4, 2)})
        print(
            f"测试 {ty}: 选中 {best_d:<11} (训练 {best_c:+.2f}%) -> 盲测 {oos:+.2f}% "
            f"| D4 冻结盲测 {oos4:+.2f}%",
            flush=True,
        )
    print(f"\n滚动前推累计（2023-2026）: 优化后 {(oos_best-1)*100:+.2f}% vs D4冻结 {(oos_d4-1)*100:+.2f}%")

    out = os.path.join(ROOT, "output", "backtest_step3_detector.csv")
    pd.DataFrame(wf_rows).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
