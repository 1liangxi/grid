"""Pure diagnosis of the ETH 2024 'false-calm' anomaly (no tuning).

Questions:
  1. Does 'past looks calm' (low rng72 / low ER) predict 'future is calm'
     equally well across years?  Is 2024 an outlier?
  2. What happens INSIDE the mis-classified sessions (single-sided move,
     path shape, time-to-breakout)?
  3. Is the anomaly specific to ETH or present in BTC/SOL too?

This script only measures; it changes no strategy parameters.
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml_funding import (  # noqa: E402
    add_funding_features, load_funding_series,
)

CN_TZ = "Asia/Shanghai"


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc",
        conn, params=(sym,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def main() -> None:
    # 1) transition rates: past-calm -> future-calm by year, all three coins
    print("=== P(future calm | past looks calm) by year ===")
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym)
        past_calm = (df["rng72"] <= df["rng72"].median()) & (df["er5"] <= df["er5"].median())
        print(f"\n{sym}:")
        for y in sorted(df["year"].unique()):
            m = (df["year"] == y) & past_calm
            if m.sum() < 5:
                continue
            cond = float(df.loc[m, "calm"].mean() * 100)
            base = float(df.loc[df["year"] == y, "calm"].mean() * 100)
            avg_ret = float(df.loc[m, "ret"].mean() * 100)
            print(f"  {y}: P(calm|past-calm)={cond:3.0f}%  (base {base:3.0f}%)  "
                  f"avg ret on past-calm={avg_ret:+.3f}%")

    # 2) ETH false-calm sessions in 2024: inside-path analysis
    eth = load_cached("ETHUSDT")
    past_calm = (eth["rng72"] <= eth["rng72"].median()) & (eth["er5"] <= eth["er5"].median())
    false24 = eth[(eth["year"] == 2024) & past_calm & (eth["calm"] == 0)]
    true24 = eth[(eth["year"] == 2024) & past_calm & (eth["calm"] == 1)]
    print(f"\n=== ETH 2024 past-calm sessions: {int((past_calm & (eth['year']==2024)).sum())} "
          f"-> true calm {len(true24)} / false calm {len(false24)} ===")
    if len(false24) == 0:
        print("  none; nothing to dissect")
        return
    df1m = load_1m("ETHUSDT")
    print("false-calm session inside paths (worst by ret):")
    for _, r in false24.sort_values("ret").head(8).iterrows():
        s = r["start"]
        sub = df1m[(df1m["ts_cn"] >= s) & (df1m["ts_cn"] < s + timedelta(days=3))]
        if len(sub) < 500:
            continue
        o = sub["close"].iloc[0]
        # path stats
        peak = sub["high"].max() / o - 1
        trough = sub["low"].min() / o - 1
        end = sub["close"].iloc[-1] / o - 1
        # time of max adverse excursion
        low_ts = sub["low"].idxmin()
        low_dt = sub.loc[low_ts, "ts_cn"]
        hours_to_low = (low_dt - s).total_seconds() / 3600
        # early breakout: first 24h range
        sub24 = sub[sub["ts_cn"] < s + timedelta(hours=24)]
        rng24 = (sub24["high"].max() - sub24["low"].min()) / o if len(sub24) else np.nan
        print(f"  {s.strftime('%Y-%m-%d')}: ret={r['ret']*100:+.2f}% "
              f"peak={peak*100:+.1f}% trough={trough*100:+.1f}% end={end*100:+.1f}% "
              f"hours_to_low={hours_to_low:.0f} rng24h={rng24*100:.1f}% "
              f"rng72={r['rng72']:.3f} er5={r['er5']:.2f}")

    # compare with true-calm sessions
    print("\ntrue-calm session paths (worst 4 by ret):")
    for _, r in true24.sort_values("ret").head(4).iterrows():
        s = r["start"]
        sub = df1m[(df1m["ts_cn"] >= s) & (df1m["ts_cn"] < s + timedelta(days=3))]
        if len(sub) < 500:
            continue
        o = sub["close"].iloc[0]
        trough = sub["low"].min() / o - 1
        low_ts = sub["low"].idxmin()
        low_dt = sub.loc[low_ts, "ts_cn"]
        hours_to_low = (low_dt - s).total_seconds() / 3600
        print(f"  {s.strftime('%Y-%m-%d')}: ret={r['ret']*100:+.2f}% "
              f"trough={trough*100:+.1f}% hours_to_low={hours_to_low:.0f} rng72={r['rng72']:.3f}")


if __name__ == "__main__":
    main()
