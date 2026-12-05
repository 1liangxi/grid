"""Fetch Bybit OI and account long/short ratio into data/market.db.

Binance only exposes the latest 30 days for OI / long-short / taker data.
Bybit's public market API can page back at least 3 years for:

  * OI:            GET /v5/market/open-interest
  * long/short:    GET /v5/market/account-ratio

Both endpoints require cursor pagination: the first response contains the most
recent page and a ``nextPageCursor``; pass that cursor back to walk backwards.

Storage:
  open_interest(market='bybit', symbol, timeframe='1h', ts_utc, oi, oi_value=NULL)
  sentiment(market='bybit', symbol, kind, timeframe, ts_utc, value)

For account-ratio we store both:
  kind='account_buy_ratio'  -> buyRatio
  kind='account_ls_ratio'   -> buyRatio / sellRatio

Usage:
  python scripts/fetch_bybit_oi_ratio.py
  python scripts/fetch_bybit_oi_ratio.py --symbol SOLUSDT --days 1095
  python scripts/fetch_bybit_oi_ratio.py --only oi
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import time
from datetime import datetime, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data", "market.db")
BYBIT = "https://api.bybit.com"
SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
OI_TIMEFRAME = "1h"
SENTIMENT_TIMEFRAMES = ("1h", "1d")
SLEEP = 0.25


def get(url: str, params: dict, retries: int = 8) -> dict:
    last: Exception | None = None
    for i in range(retries):
        try:
            r = requests.get(url, params=params, timeout=25)
            r.raise_for_status()
            return r.json()
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET {url} {params} failed: {last}")


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS open_interest (
          market    TEXT NOT NULL DEFAULT 'fapi',
          symbol    TEXT NOT NULL,
          timeframe TEXT NOT NULL,
          ts_utc    INTEGER NOT NULL,
          oi        REAL,
          oi_value  REAL,
          PRIMARY KEY (market, symbol, timeframe, ts_utc)
        );
        CREATE TABLE IF NOT EXISTS sentiment (
          market    TEXT NOT NULL DEFAULT 'fapi',
          symbol    TEXT NOT NULL,
          kind      TEXT NOT NULL,
          timeframe TEXT NOT NULL,
          ts_utc    INTEGER NOT NULL,
          value     REAL,
          PRIMARY KEY (market, symbol, kind, timeframe, ts_utc)
        );
        CREATE TABLE IF NOT EXISTS meta (
          market    TEXT NOT NULL,
          symbol    TEXT NOT NULL,
          timeframe TEXT NOT NULL,
          first_ts_utc INTEGER,
          last_ts_utc  INTEGER,
          rows       INTEGER,
          updated_at TEXT,
          PRIMARY KEY (market, symbol, timeframe)
        );
        """
    )


def _insert_many(conn: sqlite3.Connection, sql: str, rows: list) -> None:
    for i in range(0, len(rows), 1000):
        conn.executemany(sql, rows[i : i + 1000])
    conn.commit()


def fetch_oi(conn: sqlite3.Connection, symbol: str, days: int) -> int:
    """Fetch hourly Bybit open interest, newest first, using cursor pagination."""
    end = int(time.time() * 1000)
    start = end - days * 86_400_000
    url = f"{BYBIT}/v5/market/open-interest"
    cursor = None
    total = 0
    seen: set[int] = set()

    while True:
        params = {
            "category": "linear",
            "symbol": symbol,
            "intervalTime": OI_TIMEFRAME,
            "startTime": start,
            "endTime": end,
            "limit": 200,
        }
        if cursor:
            params["cursor"] = cursor
        data = get(url, params)
        if data.get("retCode") != 0:
            raise RuntimeError(f"Bybit OI error: {data.get('retCode')} {data.get('retMsg')}")
        res = data.get("result") or {}
        lst = res.get("list") or []
        if not lst:
            break

        rows = []
        new = 0
        oldest = min(int(x["timestamp"]) for x in lst)
        for x in lst:
            ts = int(x["timestamp"])
            if ts in seen:
                continue
            seen.add(ts)
            new += 1
            oi = float(x.get("openInterest") or 0)
            rows.append(("bybit", symbol, OI_TIMEFRAME, ts, oi, None))
        _insert_many(
            conn,
            "INSERT OR REPLACE INTO open_interest "
            "(market, symbol, timeframe, ts_utc, oi, oi_value) "
            "VALUES (?,?,?,?,?,?)",
            rows,
        )
        total += new
        if oldest <= start:
            break
        cursor = res.get("nextPageCursor")
        if not cursor:
            break
        time.sleep(SLEEP)

    return total


def fetch_account_ratio(conn: sqlite3.Connection, symbol: str, period: str, days: int) -> int:
    """Fetch Bybit account buy/sell ratio and store raw buy + long/short ratio."""
    end = int(time.time() * 1000)
    start = end - days * 86_400_000
    url = f"{BYBIT}/v5/market/account-ratio"
    cursor = None
    total = 0
    seen: set[int] = set()

    while True:
        params = {
            "category": "linear",
            "symbol": symbol,
            "period": period,
            "startTime": start,
            "endTime": end,
            "limit": 500,
        }
        if cursor:
            params["cursor"] = cursor
        data = get(url, params)
        if data.get("retCode") != 0:
            raise RuntimeError(
                f"Bybit account-ratio error: {data.get('retCode')} {data.get('retMsg')}"
            )
        res = data.get("result") or {}
        lst = res.get("list") or []
        if not lst:
            break

        rows = []
        new = 0
        oldest = min(int(x["timestamp"]) for x in lst)
        for x in lst:
            ts = int(x["timestamp"])
            if ts in seen:
                continue
            seen.add(ts)
            new += 1
            buy = float(x.get("buyRatio") or 0)
            sell = float(x.get("sellRatio") or 0)
            rows.append(("bybit", symbol, "account_buy_ratio", period, ts, buy))
            if sell > 0:
                rows.append(("bybit", symbol, "account_ls_ratio", period, ts, buy / sell))
        _insert_many(
            conn,
            "INSERT OR REPLACE INTO sentiment "
            "(market, symbol, kind, timeframe, ts_utc, value) "
            "VALUES (?,?,?,?,?,?)",
            rows,
        )
        total += new
        if oldest <= start:
            break
        cursor = res.get("nextPageCursor")
        if not cursor:
            break
        time.sleep(SLEEP)

    return total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default=None)
    ap.add_argument("--days", type=int, default=1095)
    ap.add_argument("--only", default="all", choices=("all", "oi", "sentiment"))
    args = ap.parse_args()

    symbols = [args.symbol] if args.symbol else list(SYMBOLS)
    t0 = time.time()
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA busy_timeout=30000")
    ensure_schema(conn)

    for sym in symbols:
        if args.only in ("all", "oi"):
            n = fetch_oi(conn, sym, args.days)
            print(f"[{time.time()-t0:5.0f}s] Bybit OI {sym} {OI_TIMEFRAME}: {n} rows", flush=True)
        if args.only in ("all", "sentiment"):
            for period in SENTIMENT_TIMEFRAMES:
                n = fetch_account_ratio(conn, sym, period, args.days)
                print(
                    f"[{time.time()-t0:5.0f}s] Bybit account-ratio {sym} {period}: {n} timestamps",
                    flush=True,
                )

    conn.execute(
        "INSERT OR REPLACE INTO meta "
        "(market, symbol, timeframe, first_ts_utc, last_ts_utc, rows, updated_at) "
        "VALUES ('bybit', 'ALL', 'meta', NULL, NULL, 0, ?)",
        (datetime.now(timezone.utc).isoformat(),),
    )
    conn.commit()
    conn.close()
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
