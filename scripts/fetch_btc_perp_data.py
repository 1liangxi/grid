"""Fetch BTCUSDT perpetual (USDT-M) klines from Binance public API.

Usage:
    python scripts/fetch_btc_perp_data.py --interval 5m
"""

import argparse
import csv
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://fapi.binance.com/fapi/v1/klines"
SYMBOL = "BTCUSDT"
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def fetch_klines(start_ms: int, end_ms: int, interval: str):
    out = []
    cur = start_ms
    while cur < end_ms:
        params = {
            "symbol": SYMBOL,
            "interval": interval,
            "startTime": cur,
            "endTime": end_ms,
            "limit": 1000,
        }
        for attempt in range(6):
            try:
                r = requests.get(BASE, params=params, timeout=20)
                r.raise_for_status()
                data = r.json()
                break
            except Exception as exc:  # noqa: BLE001
                print(f"  retry {attempt}: {exc}", file=sys.stderr)
                time.sleep(2 * (attempt + 1))
        else:
            raise RuntimeError("failed to fetch klines")
        if not data:
            break
        out.extend(data)
        cur = data[-1][0] + 1
        if len(data) < 1000:
            break
        time.sleep(0.12)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", default="15m", choices=["5m", "15m", "1h"])
    args = parser.parse_args()
    interval = args.interval
    out_csv = os.path.join(OUT_DIR, f"btc_perp_{interval}.csv")

    cn_tz = timezone(timedelta(hours=8))
    start_dt = datetime(2025, 12, 20, tzinfo=cn_tz)
    end_dt = datetime.now(cn_tz) + timedelta(days=1)

    os.makedirs(OUT_DIR, exist_ok=True)
    rows = fetch_klines(int(start_dt.timestamp() * 1000), int(end_dt.timestamp() * 1000), interval)
    print(f"fetched {len(rows)} klines")

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["ts_utc", "ts_cn", "open", "high", "low", "close", "volume"])
        for k in rows:
            ts_utc = datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc)
            ts_cn = ts_utc.astimezone(cn_tz)
            writer.writerow(
                [ts_utc.isoformat(), ts_cn.isoformat(), k[1], k[2], k[3], k[4], k[5]]
            )
    print(f"saved -> {out_csv}")


if __name__ == "__main__":
    main()
