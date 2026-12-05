"""Fetch daily Ethereum block gas data from Blockchair (free, no key).

One representative block per day (query by UTC day range, limit=1) gives
gas_used / gas_limit / time -> daily chain-activity signal for ETH.

Usage:
  python scripts/fetch_eth_gas.py --days 30
  python scripts/fetch_eth_gas.py                # full 2020-01-01 -> today
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")


def fetch_day(d: date) -> dict | None:
    q = f"time({d.isoformat()} 00:00:00..{d.isoformat()} 23:59:59)"
    for attempt in range(2):
        try:
            r = requests.get("https://api.blockchair.com/ethereum/blocks",
                             params={"q": q, "limit": 1}, timeout=25)
            r.raise_for_status()
            data = r.json().get("data")
            if isinstance(data, list) and data:
                b = data[0]
                return {
                    "day": d.isoformat(),
                    "ts_utc": int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000),
                    "gas_used": float(b.get("gas_used") or 0),
                    "gas_limit": float(b.get("gas_limit") or 0),
                    "block": int(b.get("id") or 0),
                }
            return None
        except Exception:  # noqa: BLE001
            time.sleep(3 * (attempt + 1))
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0, help="days to fetch (0 = full)")
    args = ap.parse_args()
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS eth_chain (
          day TEXT PRIMARY KEY,
          ts_utc INTEGER,
          gas_used REAL,
          gas_limit REAL,
          block INTEGER
        )
        """
    )
    end = date.today()
    start = end - timedelta(days=args.days) if args.days else date(2020, 1, 1)
    done = conn.execute("SELECT COUNT(*) FROM eth_chain").fetchone()[0]
    print(f"existing rows: {done}; fetching {start} -> {end} ({time.time():.0f})")
    d = start
    total = 0
    while d <= end:
        if conn.execute("SELECT 1 FROM eth_chain WHERE day=?", (d.isoformat(),)).fetchone():
            d += timedelta(days=1)
            continue
        res = fetch_day(d)
        if res:
            conn.execute(
                "INSERT OR REPLACE INTO eth_chain (day, ts_utc, gas_used, gas_limit, block) "
                "VALUES (?,?,?,?,?)",
                (res["day"], res["ts_utc"], res["gas_used"], res["gas_limit"], res["block"]))
            conn.commit()
            total += 1
        if total % 50 == 0 and total:
            print(f"  {d.isoformat()} fetched {total} ({time.time():.0f})", flush=True)
        d += timedelta(days=1)
        time.sleep(0.6)
    conn.close()
    print(f"done: fetched {total} days")


if __name__ == "__main__":
    main()
