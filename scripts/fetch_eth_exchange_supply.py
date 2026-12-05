"""Fetch Coin Metrics ETH native units held on exchanges (SplyExNtv)."""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from datetime import date, timedelta

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")
URL = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"


def fetch_range(start: date, end: date) -> list:
    params = {
        "assets": "eth",
        "metrics": "SplyExNtv",
        "frequency": "1d",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "page_size": 10000,
    }
    r = requests.get(URL, params=params, timeout=60)
    r.raise_for_status()
    rows = []
    for x in r.json().get("data", []):
        rows.append(
            (
                int(pd.Timestamp(x["time"], tz="UTC").timestamp() * 1000),
                float(x["SplyExNtv"]),
            )
        )
    return rows


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS eth_exchange_supply (
            ts_utc INTEGER PRIMARY KEY,
            native_units REAL
        )
        """
    )
    start = date(2020, 1, 1)
    end = date(2026, 8, 15)
    cur = start
    while cur < end:
        seg_end = min(cur.replace(year=cur.year + 1), end)
        rows = fetch_range(cur, seg_end)
        if rows:
            conn.executemany(
                "INSERT OR REPLACE INTO eth_exchange_supply(ts_utc, native_units) VALUES (?,?)",
                rows,
            )
            conn.commit()
        print(f"{cur}..{seg_end}: {len(rows)} rows", flush=True)
        cur = seg_end
        time.sleep(0.3)
    n = conn.execute("SELECT COUNT(*) FROM eth_exchange_supply").fetchone()[0]
    print(f"total rows={n}")
    conn.close()


if __name__ == "__main__":
    main()
