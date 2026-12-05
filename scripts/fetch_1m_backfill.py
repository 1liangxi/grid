"""Backfill 1m perp klines into data/market.db for the fleet A/B backtest.

Fetches (resumable, batched, rate-limit friendly):
  BTCUSDT perp 1m: 2024-01-01 -> now   (2025+ already present)
  ETHUSDT perp 1m: 2024-01-01 -> now   (2025+ already present)
  SOLUSDT perp 1m: 2024-01-01 -> now   (missing entirely)

Uses the Binance USDT-perpetual (fapi) endpoint directly (api.binance.com is
often unreachable without a proxy; fapi.binance.com works directly).

Usage:
  python scripts/fetch_1m_backfill.py                      # default: 2024-01-01 -> now
  python scripts/fetch_1m_backfill.py --start 2020-01-01 --end 2024-01-01
  python scripts/fetch_1m_backfill.py --symbol SOLUSDT --start 2020-01-01
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

START_MS = 1_704_067_200_000  # 2024-01-01 00:00 UTC
END_MS: int | None = None
SLEEP = 0.3
DB_PATH = os.path.join(ROOT, "data", "market.db")
BASE = "https://fapi.binance.com/fapi/v1/klines"


def fetch_batch(symbol: str, start_ms: int, end_ms: int) -> list[list]:
    params = {
        "symbol": symbol,
        "interval": "1m",
        "startTime": start_ms,
        "endTime": end_ms,
        "limit": 1000,
    }
    last_err: Exception | None = None
    for attempt in range(8):
        try:
            r = requests.get(BASE, params=params, timeout=25)
            r.raise_for_status()
            return r.json()
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            print(f"  retry {attempt}: {exc}", file=sys.stderr, flush=True)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed at {start_ms}: {last_err}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default=None, help="only fetch this symbol")
    parser.add_argument("--start", default="2024-01-01", help="start date (YYYY-MM-DD, UTC)")
    parser.add_argument("--end", default=None, help="end date (YYYY-MM-DD, UTC); default now")
    args = parser.parse_args()

    start_ms = int(datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = (
        int(datetime.strptime(args.end, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        if args.end
        else int(time.time() * 1000)
    )
    symbols = [args.symbol] if args.symbol else ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    t0 = time.time()
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA busy_timeout=30000")
    for symbol in symbols:
        print(
            f"[{time.time()-t0:6.0f}s] start {symbol} 1m backfill "
            f"({args.start} -> {args.end or 'now'})",
            flush=True,
        )
        mx_in = conn.execute(
            "SELECT MAX(ts_utc) FROM candles "
            "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc < ?",
            (symbol, end_ms),
        ).fetchone()[0]
        if mx_in is not None and mx_in >= start_ms:
            cur_start = mx_in + 1
            label = "resume"
        else:
            cur_start = start_ms
            label = "fresh"
        cur = cur_start
        total = 0
        batches = 0
        while cur < end_ms:
            data = fetch_batch(symbol, cur, end_ms)
            if not data:
                break
            rows = [
                ("perp", symbol, "1m", int(k[0]),
                 float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]))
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
                d = datetime.fromtimestamp(cur / 1000, timezone.utc)
                print(
                    f"[{time.time()-t0:6.0f}s] {symbol} {label}: batch={batches} rows={total} "
                    f"now={d.strftime('%Y-%m-%d')}",
                    flush=True,
                )
            time.sleep(SLEEP)
        conn.execute(
            "INSERT OR REPLACE INTO meta (market, symbol, timeframe, first_ts_utc, "
            "last_ts_utc, rows, updated_at) "
            "SELECT 'perp', ?, '1m', MIN(ts_utc), MAX(ts_utc), COUNT(*), ? FROM candles "
            "WHERE market='perp' AND symbol=? AND timeframe='1m'",
            (
                symbol,
                time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                symbol,
            ),
        )
        conn.commit()
        print(
            f"[{time.time()-t0:6.0f}s] {symbol} 1m {label}: fetched {total} rows "
            f"in {batches} batches",
            flush=True,
        )
    conn.close()
    print(f"done in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
