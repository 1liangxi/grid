"""Deployment cadence: 72h rolling windows vs weekly (BTC 1m, ER gate)."""

from __future__ import annotations

import os
import sys
from datetime import timedelta

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import (  # noqa: E402
    load_1m,
    build_features,
    cooldown_series,
    stats_from_weeks,
    print_split,
    CAP,
    NL,
)
from backtest_grid import run_neutral_live  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402

FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def build_72h_windows(df1m, f):
    """Every 72h from the first full bar; ER gate + adaptive width at each start."""
    rows = []
    start = df1m["ts_cn"].min().normalize() + timedelta(days=2)
    end_cn = df1m["ts_cn"].max()
    cur = start
    n = 0
    while cur + timedelta(hours=72) <= end_cn:
        ws_utc = cur.tz_convert("UTC")
        fh = f[f.index <= ws_utc]
        if len(fh) < 72:
            cur += timedelta(hours=72)
            continue
        st = fh.iloc[-1]
        rp = float(st["rng72"] if 0.02 <= st["rng72"] <= 0.06 else (0.02 if st["rng72"] < 0.02 else 0.06))
        sub = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < cur + timedelta(hours=72))]
        if len(sub) < 1000:
            cur += timedelta(hours=72)
            continue
        res = run_neutral_live(
            sub, CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.02, skip_band=0.25,
        )
        rows.append({
            "start": cur,
            "year": cur.year,
            "er24": st["er24"],
            "rv24": st["rv24"],
            "ret": res["net_pnl_pct"] / 100.0,
            "stopped": res["stopped"],
        })
        n += 1
        cur += timedelta(hours=72)
    return pd.DataFrame(rows)


def main() -> None:
    df1m = load_1m("BTCUSDT")
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)
    w72 = build_72h_windows(df1m, f)
    print(f"72h windows: {len(w72)}")

    for year in (2025, 2026, None):
        wk = w72 if year is None else w72[w72["year"] == year]
        if wk.empty:
            continue
        rows = [
            ("24/7（72h窗口）", stats_from_weeks(wk["ret"])),
            ("ER<0.30 门控（72h窗口）", stats_from_weeks(cooldown_series(wk, er_thr=0.30))),
        ]
        print_split(f"{year or '2025+2026'} · 72h 部署节奏", rows)


if __name__ == "__main__":
    main()
