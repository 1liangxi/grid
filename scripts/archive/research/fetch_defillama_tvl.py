"""Fetch DefiLlama historical chain TVL for Ethereum and Solana."""

from __future__ import annotations

import os
import sqlite3
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")
CHAINS = ("Ethereum", "Solana")


def fetch(chain: str) -> list[dict]:
    r = requests.get(
        "https://api.llama.fi/v2/historicalChainTvl/" + chain,
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


def main() -> None:
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chain_tvl (
          chain TEXT NOT NULL,
          ts_utc INTEGER NOT NULL,
          tvl REAL,
          PRIMARY KEY (chain, ts_utc)
        )
        """
    )
    for chain in CHAINS:
        data = fetch(chain)
        rows = []
        for x in data:
            ts = int(x["date"]) * 1000
            tvl = float(x.get("tvl") or 0)
            rows.append((chain, ts, tvl))
        conn.executemany(
            "INSERT OR REPLACE INTO chain_tvl (chain, ts_utc, tvl) VALUES (?,?,?)",
            rows,
        )
        conn.commit()
        print(f"{chain}: {len(rows)} rows", flush=True)
        time.sleep(0.5)
    conn.close()


if __name__ == "__main__":
    main()
