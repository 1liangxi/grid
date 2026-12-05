"""Multi-market long-history validation: spot BTC/ETH/BNB/SOL daily, D40+200MA."""

from __future__ import annotations

import os
import sqlite3
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from trend_breakout_scan import run_breakout  # noqa: E402

SYMBOLS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"]


def load_daily(symbol: str, market: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market=? AND symbol=? AND timeframe='1d' ORDER BY ts_utc",
        conn, params=(market, symbol),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    return df.set_index("ts_utc").sort_index()


def main() -> None:
    all_trades: list[dict] = []
    print(f"{'市场':<10}{'区间':<22}{'交易':>5}{'累计%':>9}{'年化%':>8}{'回撤%':>7}")
    for symbol in SYMBOLS:
        daily = load_daily(symbol, "spot")
        trades = run_breakout(daily, 40, 20, risk_pct=0.02, ma_filter=True, ma_len=200, funding_rate=0.0)
        rets = np.array([t["ret"] for t in trades])
        if not len(trades):
            continue
        eq = np.cumprod(1 + rets) * 10_000
        peak = np.maximum.accumulate(eq)
        dd = ((eq - peak) / peak).min()
        years = (daily.index[-1] - daily.index[0]).days / 365.25
        cagr = (1 + np.prod(1 + rets)) ** (1 / years) - 1
        print(
            f"{symbol:<10}{str(daily.index[0].date()):<10}~{str(daily.index[-1].date()):<11}"
            f"{len(trades):>5}{(np.prod(1+rets)-1)*100:>9.1f}{cagr*100:>8.1f}{dd*100:>7.1f}"
        )
        for t in trades:
            t["symbol"] = symbol
        all_trades.extend(trades)

    rets = np.array([t["ret"] for t in all_trades])
    years = 9.0
    eq = np.cumprod(1 + rets) * 10_000
    peak = np.maximum.accumulate(eq)
    dd = ((eq - peak) / peak).min()
    cagr = (1 + np.prod(1 + rets)) ** (1 / years) - 1
    print(f"\n=== 合并样本（4 市场，约 2017-2026）===")
    print(f"交易数: {len(rets)} | 累计 {(np.prod(1+rets)-1)*100:+.1f}% | 年化约 {cagr*100:.1f}% | 回撤 {dd*100:.1f}%")
    print(f"胜率 {(rets>0).mean()*100:.0f}% | 平均盈利 {rets[rets>0].mean()*100:+.1f}% | 平均亏损 {rets[rets<=0].mean()*100:+.1f}%")
    top3 = np.sort(rets)[-3:]
    print(f"前3大盈利: {top3.sum()/rets.sum()*100:.0f}% ({[f'{x*100:+.0f}%' for x in top3]})")

    # per calendar year (all markets pooled)
    by_year = {}
    for t in all_trades:
        by_year.setdefault(t["exit_day"].year, []).append(t["ret"])
    print("\n逐年（合并口径）:")
    for y in sorted(by_year):
        r = np.array(by_year[y])
        print(f"  {y}: n={len(r):>2} cum={np.prod(1+r)-1:+7.1%}")


if __name__ == "__main__":
    main()
