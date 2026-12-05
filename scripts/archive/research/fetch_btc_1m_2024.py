"""Fetch BTCUSDT perpetual 1m klines for 2024 into data/market.db.

Slow batched pull (1000/batch, 0.3s pause) to avoid Binance rate limits;
each batch is committed immediately so the run can be resumed.

Usage:
  python scripts/fetch_btc_1m_2024.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data", "market.db")
BASE = "https://fapi.binance.com/fapi/v1/klines"
SYMBOL = "BTCUSDT"

START_MS = 1_704_067_200_000  # 2024-01-01 00:00 UTC
END_MS = 1_735_689_600_000  # 2025-01-01 00:00 UTC
SLEEP = 0.3


def fetch_batch(start_ms: int) -> list[list]:
    params = {
        "symbol": SYMBOL,
        "interval": "1m",
        "startTime": start_ms,
        "endTime": END_MS,
        "limit": 1000,
    }
    last_err: Exception | None = None
    for attempt in range(6):
        try:
            r = requests.get(BASE, params=params, timeout=20)
            r.raise_for_status()
            return r.json()
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            print(f"  retry {attempt}: {exc}", file=sys.stderr)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed at {start_ms}: {last_err}")


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = START_MS
    total = 0
    batches = 0
    t0 = time.time()
    while cur < END_MS:
        data = fetch_batch(cur)
        if not data:
            break
        rows = [
            (
                "perp", SYMBOL, "1m", int(k[0]),
                float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]),
            )
            for k in data
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO candles "
            "(market, symbol, timeframe, ts_utc, open, high, low, close, volume) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            rows,
        )
        conn.commit()
        total += len(rows)
        batches += 1
        cur = int(data[-1][0]) + 1
        if batches % 50 == 0:
            pct = (cur - START_MS) / (END_MS - START_MS) * 100
            print(
                f"[{time.time()-t0:6.0f}s] batch={batches} rows={total} "
                f"({pct:.1f}%) last={data[-1][0]}",
                flush=True,
            )
        time.sleep(SLEEP)
    conn.close()
    print(f"done: {total} klines in {batches} batches ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
