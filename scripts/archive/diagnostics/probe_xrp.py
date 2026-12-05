"""Quick XRP structure probe: fetch daily klines, compute range-time stats,
compare with BTC/ETH/SOL.  Decides whether full 1m backfill is worthwhile."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from range_time_stats import load_1h, range_days  # noqa: E402


def fetch_daily(sym: str) -> pd.DataFrame:
    rows = []
    cur = 1_577_836_800_000  # 2020-01-01
    end = int(time.time() * 1000)
    while cur < end:
        r = requests.get("https://fapi.binance.com/fapi/v1/klines",
                         params={"symbol": sym, "interval": "1d",
                                 "startTime": cur, "endTime": end, "limit": 1000},
                         timeout=25)
        r.raise_for_status()
        data = r.json()
        if not data:
            break
        rows.extend(data)
        cur = int(data[-1][0]) + 86_400_000
        time.sleep(0.3)
    df = pd.DataFrame(rows, columns=["ts", "o", "h", "l", "c", "v"] +
                                     [f"x{i}" for i in range(6)])
    df = df[["ts", "o", "h", "l", "c"]].astype(float)
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df.set_index("ts")


def main() -> None:
    d = fetch_daily("XRPUSDT")
    print(f"XRP daily rows: {len(d)}, {d.index.min()} -> {d.index.max()}")
    c = d["c"]
    lr = np.log(c / c.shift(1))
    d["er7"] = lr.rolling(7).sum().abs() / lr.abs().rolling(7).sum()
    d["rng7"] = (d["h"].rolling(7).max() - d["l"].rolling(7).min()) / c
    dd = d.dropna(subset=["er7"])
    er_med = dd["er7"].median()
    rng_med = dd["rng7"].median()
    in_band = float(((dd["er7"] < 0.30) & (dd["rng7"] >= 0.02) & (dd["rng7"] <= 0.08)).mean() * 100)
    print(f"\nXRP: 7dER med={er_med:.2f}  med7dAmp={rng_med*100:.1f}%  "
          f"range-share(2-8%)={in_band:.1f}%")
    print("\nyearly:")
    dd["year"] = dd.index.tz_convert("Asia/Shanghai").year
    for y in sorted(dd["year"].unique()):
        sub = dd[dd["year"] == y]
        ret = float(sub["c"].iloc[-1] / sub["c"].iloc[0] - 1) * 100
        print(f"  {y}: ret={ret:+7.1f}%  er7med={sub['er7'].median():.2f}  "
              f"range_share={((sub['er7']<0.30)&(sub['rng7']>=0.02)&(sub['rng7']<=0.08)).mean()*100:4.1f}%")

    # comparison with BTC/ETH/SOL from existing data
    print("\n=== comparison (BTC/ETH/SOL from DB) ===")
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        h = load_1h(sym)
        dd2 = range_days(h).dropna(subset=["er7"])
        inb = float(((dd2["er7"] < 0.30) & (dd2["rng7"] >= 0.02) & (dd2["rng7"] <= 0.08)).mean() * 100)
        print(f"  {sym}: range-share(2-8%)={inb:.1f}%")


if __name__ == "__main__":
    main()
