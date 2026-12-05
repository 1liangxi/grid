"""Weekend-only window (Sat 00:00 -> Mon 00:00 CN) with ER gate (BTC 1m)."""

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
    CAP,
    NL,
)
from backtest_grid import run_neutral_live  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402

FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def main() -> None:
    df1m = load_1m("BTCUSDT")
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)

    rows = []
    cur = df1m["ts_cn"].min().normalize()
    cur += timedelta(days=(5 - cur.weekday()) % 7)
    end_cn = df1m["ts_cn"].max()
    while cur + timedelta(days=2) <= end_cn:
        ws_utc = cur.tz_convert("UTC")
        fh = f[f.index <= ws_utc]
        if len(fh) >= 72:
            st = fh.iloc[-1]
            rp = float(st["rng72"] if 0.02 <= st["rng72"] <= 0.06 else (0.02 if st["rng72"] < 0.02 else 0.06))
            sub = df1m[(df1m["ts_cn"] >= cur) & (df1m["ts_cn"] < cur + timedelta(days=2))]
            if len(sub) >= 1000:
                res = run_neutral_live(
                    sub, CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
                    stop_buffer=0.02, skip_band=0.25,
                )
                rows.append({
                    "start": cur, "year": cur.year,
                    "er24": st["er24"], "rv24": st["rv24"],
                    "ret": res["net_pnl_pct"] / 100.0,
                    "bh": res["buy_hold_pnl_pct"] / 100.0,
                    "stopped": res["stopped"],
                    "trips": res["round_trips"],
                })
        cur += timedelta(days=7)
    w = pd.DataFrame(rows)
    print(f"weekend sessions: {len(w)}")

    from regime_research import cooldown_series, stats_from_weeks, print_split
    for year in (2025, 2026, None):
        wk = w if year is None else w[w["year"] == year]
        if wk.empty:
            continue
        rows_out = [
            ("周末 24/7 网格", stats_from_weeks(wk["ret"])),
            ("周末 ER<0.30 门控", stats_from_weeks(cooldown_series(wk, er_thr=0.30))),
            ("周末买入持有", stats_from_weeks(wk["bh"])),
        ]
        print_split(f"{year or '2025+2026'} · 周末窗口", rows_out)


if __name__ == "__main__":
    main()
