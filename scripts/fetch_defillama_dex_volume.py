"""Fetch DefiLlama historical chain-level DEX volume for Ethereum and Solana."""

from __future__ import annotations

import os
import sqlite3
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")
CHAINS = ("Ethereum", "Solana")


def fetch(chain: str) -> list[list]:
    r = requests.get(
        "https://api.llama.fi/overview/dexs/" + chain,
        params={
            "excludeTotalDataChart": "false",
            "excludeTotalDataChartBreakdown": "true",
        },
        timeout=60,
    )
    r.raise_for_status()
    return r.json().get("totalDataChart", [])


def main() -> None:
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chain_dex_volume (
          chain TEXT NOT NULL,
          ts_utc INTEGER NOT NULL,
          volume_usd REAL,
          PRIMARY KEY (chain, ts_utc)
        )
        """
    )
    for chain in CHAINS:
        data = fetch(chain)
        rows = []
        for x in data:
            ts = int(x[0]) * 1000
            vol = float(x[1] if len(x) > 1 else 0)
            rows.append((chain, ts, vol))
        conn.executemany(
            "INSERT OR REPLACE INTO chain_dex_volume (chain, ts_utc, volume_usd) VALUES (?,?,?)",
            rows,
        )
        conn.commit()
        print(f"{chain}: {len(rows)} rows", flush=True)
        time.sleep(0.5)
    conn.close()


if __name__ == "__main__":
    main()
