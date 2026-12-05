"""Combined portfolio: ER-gated grid (base) + 200MA-filtered trend (satellite)."""

from __future__ import annotations

import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import (  # noqa: E402
    load_1m,
    build_features,
    build_weeks,
    cooldown_series,
    stats_from_weeks,
    print_split,
)
from trend_breakout_scan import run_breakout, agg  # noqa: E402


def main() -> None:
    symbol = "BTCUSDT"
    import sqlite3

    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    daily = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol='BTCUSDT' AND timeframe='1d' ORDER BY ts_utc",
        conn,
    )
    conn.close()
    daily["ts_utc"] = pd.to_datetime(daily["ts_utc"], unit="ms", utc=True)
    daily = daily.set_index("ts_utc").sort_index()

    df1m = load_1m(symbol)
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)

    weeks = build_weeks(df1m, h, f)
    grid_ret = cooldown_series(weeks, er_thr=0.30)

    # trend leg weekly returns (200MA-filtered D40, risk 1% and 2%)
    trend_rows = {}
    for risk in (0.01, 0.02):
        trades = run_breakout(
            daily, 40, 20, risk_pct=risk, ma_filter=True, ma_len=200,
            start_ts=pd.Timestamp("2025-01-01", tz="UTC"),
        )
        # convert trades to weekly returns via daily equity
        eq = pd.Series(10_000.0, index=daily.index)
        for t in trades:
            d = t["exit_day"].normalize()
            eq.loc[d:] += t["pnl"]
        wr = eq.tz_convert("Asia/Shanghai").resample("W-MON").last().pct_change().dropna()
        trend_rows[risk] = wr
        print(f"trend D40+200MA risk={risk*100:.0f}%: trades={len(trades)}")

    grid = pd.DataFrame({"week_start": weeks["week_start"], "grid": grid_ret.values})
    grid["week_start"] = grid["week_start"].dt.tz_localize(None)

    for risk, wr in trend_rows.items():
        tr = wr.reset_index()
        tr.columns = ["ts", "trend"]
        tr["ts"] = tr["ts"].dt.tz_localize(None)
        m = grid.merge(tr, left_on="week_start", right_on="ts", how="left").fillna(0.0)
        m["year"] = m["week_start"].dt.year
        for w in (0.3, 0.5, 0.7):
            m["port"] = w * m["grid"] + (1 - w) * m["trend"]
            rows = [
                (f"网格{w*100:.0f}% + 趋势{100-w*100:.0f}% · 2025", stats_from_weeks(m.loc[m["year"] == 2025, "port"])),
                (f"网格{w*100:.0f}% + 趋势{100-w*100:.0f}% · 2026", stats_from_weeks(m.loc[m["year"] == 2026, "port"])),
                (f"网格{w*100:.0f}% + 趋势{100-w*100:.0f}% · 合并", stats_from_weeks(m["port"])),
            ]
            print_split(f"组合 · 趋势腿 risk={risk*100:.0f}%", rows)

    # ---- robustness: MA length / breakout window neighborhood (50/50, risk 2%) ----
    print_split("稳健性检查 · 网格50% + 趋势50%（risk 2%）", [])
    for ma_len, n in ((150, 40), (200, 40), (250, 40), (200, 20), (200, 55)):
        trades = run_breakout(
            daily, n, max(2, n // 2), risk_pct=0.02, ma_filter=True, ma_len=ma_len,
            start_ts=pd.Timestamp("2025-01-01", tz="UTC"),
        )
        eq = pd.Series(10_000.0, index=daily.index)
        for t in trades:
            d = t["exit_day"].normalize()
            eq.loc[d:] += t["pnl"]
        wr = eq.tz_convert("Asia/Shanghai").resample("W-MON").last().pct_change().dropna()
        tr = wr.reset_index()
        tr.columns = ["ts", "trend"]
        tr["ts"] = tr["ts"].dt.tz_localize(None)
        m = grid.merge(tr, left_on="week_start", right_on="ts", how="left").fillna(0.0)
        m["year"] = m["week_start"].dt.year
        m["port"] = 0.5 * m["grid"] + 0.5 * m["trend"]
        s25 = stats_from_weeks(m.loc[m["year"] == 2025, "port"])
        s26 = stats_from_weeks(m.loc[m["year"] == 2026, "port"])
        sall = stats_from_weeks(m["port"])
        print(
            f"MA{ma_len} D{n:<3} trades={len(trades):>2} | 2025 {s25['cum']*100:+6.2f}% "
            f"| 2026 {s26['cum']*100:+6.2f}% | 合并 {sall['cum']*100:+6.2f}% dd={sall['maxdd']*100:5.2f}%"
        )


if __name__ == "__main__":
    main()
