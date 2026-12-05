"""Walk-forward validation of sampling-stable detector replacements (BTC only).

Candidates (all causal, weekly cadence, 10-ish levels swept {8,10,12}):
  D4      rng72 in [0.03,0.06] and er24<0.30            (fragile baseline)
  B       rng72 band and er24_med<{0.30,0.35,0.40}      (24h ER median)
  C       rng72 band and prior-week 7d ER < {0.35,0.40,0.45,0.50}

Overlay: cooldown 1w + 5% distance (strictly causal, prev-week close).
Protocol: test years 2023-2026, select best on prior 3 years, blind-test.

Usage:
  python scripts/backtest_detector_replacement_wf.py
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
COOL = 1
DIST = 0.05
LEVELS = (8, 10, 12)
TEST_YEARS = (2023, 2024, 2025, 2026)


def overlay(weeks: pd.DataFrame, raw: np.ndarray) -> np.ndarray:
    out = np.zeros(len(weeks), dtype=bool)
    last_stop = -10**9
    stop_close = None
    prev = None
    stopped = weeks["stopped"].to_numpy()
    for i, row in enumerate(weeks.itertuples()):
        ok = bool(raw[i])
        if i - last_stop <= COOL:
            ok = False
        if ok and stop_close is not None and prev is not None:
            if abs(prev / stop_close - 1) < DIST:
                ok = False
        if ok:
            out[i] = True
            if stopped[i]:
                last_stop = i
                stop_close = row.week_close
        prev = row.week_close
    return out


def year_ret(weeks: pd.DataFrame, dep: np.ndarray, year: int) -> float:
    m = weeks["year"].to_numpy() == year
    r = np.where(m & dep, weeks["ret"].to_numpy(), 0.0)
    r = r[m]
    return float((1 + r).prod() - 1) * 100


def main() -> None:
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_btc_1m()
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    f["er24_med"] = f["er24"].rolling(24).median()
    d = df1m.set_index("ts_utc").resample("1D").last().dropna()
    d["lr"] = np.log(d["close"] / d["close"].shift(1))

    def prior_week_er(ws: pd.Timestamp) -> float:
        lo = ws - timedelta(days=7)
        sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
        if len(sub) < 5:
            return np.nan
        lr_ = sub["lr"]
        return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0

    tables = {}
    for nl in LEVELS:
        print(f"building weekly table L{nl} ...", flush=True)
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=nl, capital=CAP, feature_shift_hours=1)
        w["er24_med"] = [
            float(f["er24_med"].asof(ws.tz_convert("UTC") - timedelta(hours=1)))
            for ws in w["week_start"]
        ]
        w["pw_er"] = [prior_week_er(ws) for ws in w["week_start"]]
        tables[nl] = w

    cands = {"D4": lambda w: (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["er24"] < 0.30)}
    for thr in (0.30, 0.35, 0.40):
        cands[f"B{int(thr*100)}"] = (
            lambda w, t=thr: (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["er24_med"] < t)
        )
    for thr in (0.35, 0.40, 0.45, 0.50):
        cands[f"C{int(thr*100)}"] = (
            lambda w, t=thr: (w["rng72"] >= 0.03) & (w["rng72"] <= 0.06) & (w["pw_er"] < t)
        )

    # walk-forward
    print("\n=== 滚动前推（训练=过去3年，盲测） ===")
    wf = []
    oos = 1.0
    for ty in TEST_YEARS:
        train = list(range(ty - 3, ty))
        best = None
        best_c = -10**9
        for nl, w in tables.items():
            for name, fn in cands.items():
                dep = overlay(w, fn(w).to_numpy())
                tm = np.isin(w["year"].to_numpy(), train)
                r = np.where(tm & dep, w["ret"].to_numpy(), 0.0)
                r = r[tm]
                c = float((1 + r).prod() - 1) * 100
                if c > best_c:
                    best_c, best = c, (nl, name)
        nl, name = best
        w = tables[nl]
        dep = overlay(w, cands[name](w).to_numpy())
        o = year_ret(w, dep, ty)
        oos *= 1 + o / 100
        wf.append({"test_year": ty, "chosen": f"L{nl}/{name}", "train_cum": round(best_c, 2), "oos_cum": round(o, 2)})
        print(f"测试 {ty}: 选中 L{nl}/{name} (训练 {best_c:+.2f}%) -> 盲测 {o:+.2f}%", flush=True)
    print(f"\n滚动前推累计（2023-2026）: {(oos-1)*100:+.2f}%")

    # frozen references (L10)
    w10 = tables[10]
    print("\n=== L10 冻结参考（盲测 2023-2026 逐年） ===")
    for name in ("D4", "B30", "C40", "C45"):
        dep = overlay(w10, cands[name](w10).to_numpy())
        yrs = {y: round(year_ret(w10, dep, y), 2) for y in TEST_YEARS}
        blind = 1.0
        for y in TEST_YEARS:
            blind *= 1 + year_ret(w10, dep, y) / 100
        print(f"  {name:<4}: 盲测 {(blind-1)*100:+.2f}% 逐年 {yrs}")

    out = os.path.join(ROOT, "output", "backtest_detector_replacement_wf.csv")
    pd.DataFrame(wf).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
