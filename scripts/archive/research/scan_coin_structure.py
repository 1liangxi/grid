"""Scan major perp coins: range-time share, trendiness, vol structure.

Finds coins with BTC-like range structure (high range-share, low ER) that are
candidates for rule-friendly weekly grids.

Usage:
  python scripts/scan_coin_structure.py
"""

from __future__ import annotations

import sys
import time

import numpy as np
import pandas as pd
import requests

SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
    "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "DOTUSDT",
    "LTCUSDT", "BCHUSDT", "ATOMUSDT", "NEARUSDT", "TRXUSDT",
    "XLMUSDT", "ETCUSDT", "UNIUSDT", "FILUSDT", "VETUSDT",
]


def fetch_daily(sym: str) -> pd.DataFrame | None:
    rows = []
    cur = 1_577_836_800_000  # 2020-01-01
    end = int(time.time() * 1000)
    for attempt in range(4):
        try:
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
                time.sleep(0.25)
            break
        except Exception as exc:  # noqa: BLE001
            print(f"  {sym} retry {attempt}: {exc}", file=sys.stderr)
            time.sleep(3 * (attempt + 1))
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["ts", "o", "h", "l", "c", "v"] + [f"x{i}" for i in range(6)])
    df = df[["ts", "o", "h", "l", "c"]].astype(float)
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df.set_index("ts")


def structure(d: pd.DataFrame) -> dict:
    c = d["c"]
    d = d.copy()
    d["lr"] = np.log(c / c.shift(1))
    lr = d["lr"]
    d["er7"] = lr.rolling(7).sum().abs() / lr.abs().rolling(7).sum()
    d["rng7"] = (d["h"].rolling(7).max() - d["l"].rolling(7).min()) / c
    dd = d.dropna(subset=["er7"])
    # range share with adaptive-ish band (fixed 2-8% like our definition)
    range_share = float(((dd["er7"] < 0.30) & (dd["rng7"] >= 0.02) & (dd["rng7"] <= 0.08)).mean() * 100)
    # trendiness: median 7d ER
    er_med = float(dd["er7"].median())
    rng_med = float(dd["rng7"].median())
    ann_vol = float(dd["lr"].std() * np.sqrt(365) * 100)
    # rule-friendliness proxy: deploy range-share weeks, avg "goodness"
    # P(future calm | past calm) over 7d
    past = (dd["er7"] < 0.30) & (dd["rng7"] >= 0.02) & (dd["rng7"] <= 0.08)
    fut = past.shift(-7)
    valid = past & fut.notna()
    lift = float(fut[valid].mean() - fut.dropna().mean()) if valid.sum() > 20 else np.nan
    return {"range_share": range_share, "er_med": er_med, "rng_med": rng_med,
            "ann_vol": ann_vol, "lift": lift}


def main() -> None:
    t0 = time.time()
    results = []
    for sym in SYMBOLS:
        d = fetch_daily(sym)
        if d is None or len(d) < 500:
            print(f"{sym}: insufficient data ({0 if d is None else len(d)})", flush=True)
            continue
        s = structure(d)
        results.append((sym, len(d), s))
        print(f"{sym}: days={len(d)} range_share={s['range_share']:.1f}% "
              f"er7med={s['er_med']:.2f} rng7med={s['rng_med']*100:.1f}% "
              f"vol={s['ann_vol']:.0f}% lift={s['lift']:+.2f}", flush=True)
    results.sort(key=lambda x: -x[2]["range_share"])
    print("\n=== ranked by range_share (BTC-like = high share, low ER) ===")
    for sym, days, s in results:
        print(f"  {sym:10s}: range_share={s['range_share']:5.1f}%  "
              f"er7med={s['er_med']:.2f}  rng7med={s['rng_med']*100:4.1f}%  "
              f"lift={s['lift']:+.2f}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
