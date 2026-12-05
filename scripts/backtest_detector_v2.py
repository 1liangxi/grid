"""Detector v2 experiments: one-at-a-time + walk-forward (BTC only, L10 frozen).

Pre-registered candidates (small fixed set, no infinite tuning):
  B0  baseline          rng72 in [0.03,0.06] & prior-week 7d ER < 0.45
  C1  two-week confirm  B0 & ER of the week before last < 0.45
  C2  adaptive quantile rng72 <= P65(26w) & pw_er <= P50(26w)   [and 52w]
  C3  consensus score   >=N/5 of {rng72 band, pw_er<0.45, adx_d<30,
                        pos in mid-60%, prior-week |ret|<3%}     [N=3,4]

Protocol: overlay = cooldown 1w + 5% distance (causal). Walk-forward test
years 2023-2026 (select on prior 3y by training cumulative). Report frozen
blind for every candidate + sampling invariance (±2h) for the winner.

Usage:
  python scripts/backtest_detector_v2.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features  # noqa: E402

CAP = 10_000.0
TEST_YEARS = (2023, 2024, 2025, 2026)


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


def stats(w: pd.DataFrame, dep: np.ndarray) -> dict:
    ret = np.where(dep, w["ret"].to_numpy(), 0.0)
    eq = np.cumprod(1 + ret)
    cum = float(eq[-1] - 1) * 100
    peak = np.maximum.accumulate(eq)
    dd = -float(np.min((eq - peak) / peak)) * 100
    blind = 1.0
    yrs = {}
    for y in range(2020, 2027):
        m = w["year"].to_numpy() == y
        if not m.any():
            continue
        r = np.where(m & dep, w["ret"].to_numpy(), 0.0)[m]
        yrs[y] = round(float((1 + r).prod() - 1) * 100, 2)
        if y in TEST_YEARS:
            blind *= 1 + float((1 + r).prod() - 1)
    return {"cum": round(cum, 2), "dd": round(dd, 2), "blind": round((blind - 1) * 100, 2),
            "n": int(dep.sum()), "yrs": yrs}


def week_er_window(ws: pd.Timestamp, k: int, d: pd.DataFrame) -> float:
    """ER of the k-th complete week before ws (k=1 -> the prior week)."""
    lo = ws - timedelta(days=7 * k)
    hi = ws - timedelta(days=7 * (k - 1))
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < hi)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))
    # daily ADX14
    up = d["high"].diff(); dn = -d["low"].diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    tr = pd.Series(np.maximum(d["high"] - d["low"],
                              np.maximum((d["high"] - d["close"].shift(1)).abs(),
                                         (d["low"] - d["close"].shift(1)).abs())), index=d.index)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    pdi = 100 * plus.ewm(alpha=1 / 14, adjust=False).mean() / atr
    mdi = 100 * minus.ewm(alpha=1 / 14, adjust=False).mean() / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    d["adx"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

    print("building weekly table L10 ...", flush=True)
    w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=CAP, feature_shift_hours=1)
    w["pw_er"] = [week_er_window(ws, 1, d) for ws in w["week_start"]]
    w["pw_er2"] = [week_er_window(ws, 2, d) for ws in w["week_start"]]
    w["adx_d"] = [
        float(d["adx"].asof((ws - timedelta(days=1)).tz_convert("UTC")))
        for ws in w["week_start"]
    ]
    w["wk_ret"] = [
        abs(float(d["close"].asof((ws - timedelta(days=1)).tz_convert("UTC"))) /
            float(d["close"].asof((ws - timedelta(days=8)).tz_convert("UTC"))) - 1)
        for ws in w["week_start"]
    ]
    w["rng_p65_26"] = w["rng72"].rolling(26, min_periods=13).quantile(0.65).shift(1)
    w["er_p50_26"] = w["pw_er"].rolling(26, min_periods=13).median().shift(1)
    w["rng_p65_52"] = w["rng72"].rolling(52, min_periods=26).quantile(0.65).shift(1)
    w["er_p50_52"] = w["pw_er"].rolling(52, min_periods=26).median().shift(1)

    rng = (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06)
    er = w["pw_er"] < 0.45
    adx = w["adx_d"] < 30
    pos = (w["pos72"] >= 0.2) & (w["pos72"] <= 0.8)
    small = w["wk_ret"] < 0.03

    cands = {
        "B0 基线": rng & er,
        "C1 两周确认": rng & er & (w["pw_er2"] < 0.45),
        "C2a 分位26w": (w["rng72"] <= w["rng_p65_26"]) & (w["pw_er"] <= w["er_p50_26"]),
        "C2b 分位52w": (w["rng72"] <= w["rng_p65_52"]) & (w["pw_er"] <= w["er_p50_52"]),
        "C3a 共识>=3": (rng.astype(int) + er.astype(int) + adx.astype(int)
                        + pos.astype(int) + small.astype(int)) >= 3,
        "C3b 共识>=4": (rng.astype(int) + er.astype(int) + adx.astype(int)
                        + pos.astype(int) + small.astype(int)) >= 4,
    }

    print("\n=== 全样本统计（含叠加） ===")
    deps = {}
    for name, raw in cands.items():
        dep = overlay(w, raw.to_numpy())
        deps[name] = dep
        s = stats(w, dep)
        print(f"{name:<12}: 全样本 {s['cum']:+.2f}% DD {s['dd']:.2f}% 盲测 {s['blind']:+.2f}% "
              f"部署{s['n']} 逐年{s['yrs']}", flush=True)

    print("\n=== 滚动前推（训练=过去3年，盲测） ===")
    oos = 1.0
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best_n, best_c = None, -10**9
        for name, dep in deps.items():
            tm = np.isin(w["year"].to_numpy(), train)
            r = np.where(tm & dep, w["ret"].to_numpy(), 0.0)[tm]
            c = float((1 + r).prod() - 1) * 100
            if c > best_c:
                best_n, best_c = name, c
        dep = deps[best_n]
        m = w["year"].to_numpy() == ty
        r = np.where(m & dep, w["ret"].to_numpy(), 0.0)[m]
        o = float((1 + r).prod() - 1) * 100
        oos *= 1 + o / 100
        print(f"测试 {ty}: 选中 {best_n} (训练 {best_c:+.2f}%) -> 盲测 {o:+.2f}%", flush=True)
    print(f"滚动前推累计（2023-2026）: {(oos-1)*100:+.2f}%")

    out = os.path.join(ROOT, "output", "backtest_detector_v2.csv")
    pd.DataFrame([{"candidate": k, **stats(w, v)} for k, v in deps.items()]).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
