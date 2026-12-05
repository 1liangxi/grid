"""Fetch BTCUSDT 15m klines from Binance public API and cache to CSV."""

import csv
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://api.binance.com/api/v3/klines"
SYMBOL = "BTCUSDT"
INTERVAL = "15m"

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
OUT_CSV = os.path.join(OUT_DIR, "btc_15m.csv")


def utc_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def fetch_klines(start_ms: int, end_ms: int):
    out = []
    cur = start_ms
    while cur < end_ms:
        params = {
            "symbol": SYMBOL,
            "interval": INTERVAL,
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
        time.sleep(0.15)
    return out


def main():
    cn_tz = timezone(timedelta(hours=8))
    # A little before the first target weekend, through today (plus buffer).
    start_dt = datetime(2025, 12, 20, tzinfo=cn_tz)
    end_dt = datetime.now(cn_tz) + timedelta(days=1)

    os.makedirs(OUT_DIR, exist_ok=True)
    rows = fetch_klines(utc_ms(start_dt), utc_ms(end_dt))
    print(f"fetched {len(rows)} klines")

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["ts_utc", "ts_cn", "open", "high", "low", "close", "volume"])
        for k in rows:
            ts_utc = datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc)
            ts_cn = ts_utc.astimezone(cn_tz)
            writer.writerow(
                [
                    ts_utc.isoformat(),
                    ts_cn.isoformat(),
                    k[1],
                    k[2],
                    k[3],
                    k[4],
                    k[5],
                ]
            )
    print(f"saved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
