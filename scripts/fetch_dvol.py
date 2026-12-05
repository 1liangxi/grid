"""Fetch Deribit DVOL (30d implied volatility index) into market.db.

Deribit public API, no auth.  DVOL starts 2021-06 for BTC (and ETH).

Usage:
  python scripts/fetch_dvol.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")
URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"


def fetch(currency: str, start_ms: int, end_ms: int) -> list:
    rows = []
    cur = start_ms
    while cur < end_ms:
        # page in ~400-day windows (API caps the number of returned rows)
        seg_end = min(cur + 400 * 86_400_000, end_ms)
        data = []
        for attempt in range(5):
            try:
                r = requests.get(
                    URL,
                    params={"currency": currency, "start_timestamp": cur,
                            "end_timestamp": seg_end, "resolution": "1D"},
                    timeout=25,
                )
                r.raise_for_status()
                data = r.json().get("result", {}).get("data", [])
                break
            except Exception:  # noqa: BLE001
                time.sleep(2 * (attempt + 1))
        if not data:
            break
        rows.extend(data)
        cur = int(data[-1][0]) + 86_400_000
        time.sleep(0.4)
    return rows


def main() -> None:
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dvol (
          currency TEXT NOT NULL,
          ts_utc   INTEGER NOT NULL,
          open REAL, high REAL, low REAL, close REAL,
          PRIMARY KEY (currency, ts_utc)
        )
        """
    )
    start_ms = 1_622_505_600_000  # 2021-06-01
    end_ms = int(time.time() * 1000)
    for cur in ("BTC", "ETH"):
        rows = fetch(cur, start_ms, end_ms)
        data = [(cur, int(x[0]), x[1], x[2], x[3], x[4]) for x in rows]
        conn.executemany(
            "INSERT OR REPLACE INTO dvol (currency, ts_utc, open, high, low, close) "
            "VALUES (?,?,?,?,?,?)", data)
        conn.commit()
        print(f"{cur}: {len(data)} rows")
    conn.close()
    print("done")


if __name__ == "__main__":
    main()
