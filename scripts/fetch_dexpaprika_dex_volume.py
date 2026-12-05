"""Fetch daily DEX volume for major SOL/USDC and ETH/USDC pools from DexPaprika.

Stores per-pool OHLCV and a daily aggregate volume series.  Data is causal by
construction: the feature builder uses only timestamps strictly before each
grid session start.

Usage:
  python scripts/fetch_dexpaprika_dex_volume.py
"""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime, timezone

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")

NETWORKS = {
    "solana": [
        "Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE",  # Orca SOL/USDC
        "5rCf1DM8LjKTw4YqhnoLcngyZYeNnQqztScTogYHAS6",  # Meteora SOL/USDC
        "3ucNos4NbumPLZNWztqGHNFFgkHeRMBQAVemeeomsUxv",  # Raydium CLMM SOL/USDC
        "HTvjzsfX3yU6BUodCjZ5vZkUrAxMDTrBs3CJaq43ashR",  # Meteora SOL/USDC
    ],
    "ethereum": [
        "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",  # Uniswap V3 ETH/USDC
        "0xe0554a476a092703abdb3ef35c80e0d76d32939f",  # Uniswap V3 ETH/USDC
        "0x1445f32d1a74872ba41f3d8cf4022e9996120b31",  # PancakeSwap V3 ETH/USDC
        "0x7f86bf177dd4f3494b841a37e810a34dd56c829b",  # Curve ETH/USDC
        "0xe500210c7ea6bfd9f69dce044b09ef384ec2b34832f132baec3b418208e3a657",  # Uniswap V4 ETH/USDC
    ],
}

START = "2025-08-15"
INTERVAL = "24h"
LIMIT = 366


def fetch_pool(network: str, pool_id: str) -> list[dict]:
    url = f"https://api.dexpaprika.com/networks/{network}/pools/{pool_id}/ohlcv"
    r = requests.get(
        url,
        params={"start": START, "interval": INTERVAL, "limit": LIMIT},
        timeout=45,
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )
    if r.status_code != 200:
        raise RuntimeError(f"{network}/{pool_id}: HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def to_ms(value: str) -> int:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return int(dt.timestamp() * 1000)


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS dex_ohlcv (
            network TEXT NOT NULL,
            pool_id TEXT NOT NULL,
            ts_utc INTEGER NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            PRIMARY KEY (network, pool_id, ts_utc)
        );
        CREATE TABLE IF NOT EXISTS dex_volume (
            network TEXT NOT NULL,
            ts_utc INTEGER NOT NULL,
            volume_usd REAL NOT NULL,
            pool_count INTEGER NOT NULL,
            PRIMARY KEY (network, ts_utc)
        );
        """
    )


def main() -> None:
    t0 = time.time()
    conn = sqlite3.connect(DB)
    ensure_tables(conn)

    for network, pool_ids in NETWORKS.items():
        print(f"\n=== {network} ===", flush=True)
        per_pool = {}
        for pool_id in pool_ids:
            arr = fetch_pool(network, pool_id)
            rows = []
            for c in arr:
                rows.append(
                    (
                        network,
                        pool_id,
                        to_ms(c["time_open"]),
                        float(c.get("open") or 0),
                        float(c.get("high") or 0),
                        float(c.get("low") or 0),
                        float(c.get("close") or 0),
                        float(c.get("volume") or 0),
                    )
                )
            conn.executemany(
                """
                INSERT OR REPLACE INTO dex_ohlcv
                    (network, pool_id, ts_utc, open, high, low, close, volume)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
            s = pd.Series({r[2]: r[7] for r in rows})
            per_pool[pool_id] = s
            print(
                f"  {pool_id[:16]} n={len(rows)} "
                f"vol_sum={float(s.sum()):,.0f}",
                flush=True,
            )

        union = pd.DataFrame(per_pool)
        agg = union.sum(axis=1, skipna=True)
        agg_rows = [
            (network, int(ts), float(v), int(union.loc[ts].notna().sum()))
            for ts, v in agg.items()
        ]
        conn.executemany(
            """
            INSERT OR REPLACE INTO dex_volume
                (network, ts_utc, volume_usd, pool_count)
            VALUES (?, ?, ?, ?)
            """,
            agg_rows,
        )
        conn.commit()
        print(
            f"  aggregate days={len(agg_rows)} "
            f"vol_sum={float(agg.sum()):,.0f} "
            f"last={datetime.fromtimestamp(max(r[1] for r in agg_rows)/1000, tz=timezone.utc)}",
            flush=True,
        )

    conn.close()
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
