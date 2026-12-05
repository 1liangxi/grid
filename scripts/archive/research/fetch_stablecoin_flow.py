"""Load GitHub crypto-market-data stablecoin exchange netflow/reserve into DB.

Source files are downloaded to data/stablecoin_exchange_netflow.json and
data/stablecoin_exchange_reserve.json.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS stablecoin_flow (
            metric TEXT NOT NULL,
            ts_utc INTEGER NOT NULL,
            value REAL,
            PRIMARY KEY (metric, ts_utc)
        )
        """
    )
    for metric, fname in (
        ("netflow", "stablecoin_exchange_netflow.json"),
        ("reserve", "stablecoin_exchange_reserve.json"),
    ):
        path = os.path.join(ROOT, "data", fname)
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        rows = [
            (metric, int(x["timestamp"]), float(x["value"]))
            for x in obj["data"]
            if x.get("timestamp") is not None and x.get("value") is not None
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO stablecoin_flow(metric, ts_utc, value) VALUES (?,?,?)",
            rows,
        )
        conn.commit()
        print(f"{metric}: {len(rows)} rows")
    conn.close()


if __name__ == "__main__":
    main()
