"""Fetch Binance funding-rate (full history) + OI / long-short ratios (30d).

Binance free-data APIs only keep the *latest 30 days* of openInterest /
taker / long-short ratio history (startTime beyond ~30d is rejected), but the
funding-rate endpoint keeps full history back to 2020-01.  So we store:

  funding    -> BTC/ETH/SOL, full 2020->now, 8h ticks
  open_interest -> BTC/ETH/SOL, 1h + 5m, latest 30d
  sentiment  -> taker buy/sell ratio, global & top trader long/short ratios,
                latest 30d, 1h

Usage:
  python scripts/fetch_funding_oi.py [--symbol BTCUSDT] [--only funding]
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
DB_PATH = os.path.join(ROOT, "data", "market.db")
FAPI = "https://fapi.binance.com"
SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
SLEEP = 0.35


def get(url: str, params: dict, retries: int = 8) -> list:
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
        CREATE TABLE IF NOT EXISTS funding (
          symbol      TEXT NOT NULL,
          funding_time INTEGER NOT NULL,
          funding_rate REAL,
          mark_price   REAL,
          PRIMARY KEY (symbol, funding_time)
        );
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
        """
    )


def fetch_funding(conn: sqlite3.Connection, symbol: str) -> int:
    """Full history, resumable.  Returns row count inserted."""
    row = conn.execute(
        "SELECT MAX(funding_time) FROM funding WHERE symbol=?", (symbol,)
    ).fetchone()
    start = (row[0] + 1) if row and row[0] else 1_577_836_800_000
    cur, total = start, 0
    while True:
        data = get(f"{FAPI}/fapi/v1/fundingRate",
                   {"symbol": symbol, "startTime": cur, "limit": 1000})
        if not data:
            break
        rows = [(symbol, int(x["fundingTime"]),
                 float(x["fundingRate"]) if x["fundingRate"] else None,
                 float(x["markPrice"]) if x.get("markPrice") else None)
                for x in data]
        conn.executemany(
            "INSERT OR REPLACE INTO funding (symbol, funding_time, funding_rate, mark_price) "
            "VALUES (?,?,?,?)",
            rows,
        )
        conn.commit()
        total += len(rows)
        cur = int(data[-1]["fundingTime"]) + 1
        if len(data) < 1000:
            break
        time.sleep(SLEEP)
    return total


def fetch_oi(conn: sqlite3.Connection, symbol: str, period: str) -> int:
    """Latest 30d, back-paging from now (startTime is rejected beyond 30d)."""
    end = int(time.time() * 1000)
    cur, total = end, 0
    seen = set()
    while True:
        params = {"symbol": symbol, "period": period, "endTime": cur, "limit": 500}
        data = get(f"{FAPI}/futures/data/openInterestHist", params)
        if not data:
            break
        rows, last_ts, new = [], None, 0
        for x in data:
            ts = int(x["timestamp"])
            if ts in seen:
                continue
            seen.add(ts)
            new += 1
            rows.append(("fapi", symbol, period, ts,
                         float(x["sumOpenInterest"]), float(x["sumOpenInterestValue"])))
        conn.executemany(
            "INSERT OR REPLACE INTO open_interest "
            "(market, symbol, timeframe, ts_utc, oi, oi_value) VALUES (?,?,?,?,?,?)",
            rows,
        )
        conn.commit()
        total += new
        last_ts = min(int(x["timestamp"]) for x in data)
        if new == 0 or (len(seen) > 0 and last_ts < min(seen) - 1):
            break
        cur = last_ts - 1
        if cur < int(time.time() * 1000) - 32 * 86_400_000:
            break
        time.sleep(SLEEP)
    return total


def fetch_sentiment(conn: sqlite3.Connection, symbol: str, kind: str, url_path: str) -> int:
    """Latest 30d via startTime forward paging (endTime unsupported here)."""
    now = int(time.time() * 1000)
    cur = now - 30 * 86_400_000  # first page from the 30d boundary
    total = 0
    seen = set()
    while True:
        data = get(f"{FAPI}/futures/data/{url_path}",
                   {"symbol": symbol, "period": "1h", "startTime": cur, "limit": 500})
        if not data:
            break
        rows, new = [], 0
        for x in data:
            ts = int(x["timestamp"])
            if ts in seen:
                continue
            seen.add(ts)
            new += 1
            if kind == "taker_ratio":
                v = float(x["buySellRatio"])
            else:
                v = float(x["longShortRatio"])
            rows.append(("fapi", symbol, kind, "1h", ts, v))
        conn.executemany(
            "INSERT OR REPLACE INTO sentiment "
            "(market, symbol, kind, timeframe, ts_utc, value) VALUES (?,?,?,?,?,?)",
            rows,
        )
        conn.commit()
        total += new
        last_ts = max(int(x["timestamp"]) for x in data)
        if new == 0 or last_ts >= now - 60_000:
            break
        cur = last_ts + 1
        if cur >= now:
            break
        time.sleep(SLEEP)
    return total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default=None)
    ap.add_argument("--only", default=None,
                    choices=("funding", "oi", "sentiment"))
    args = ap.parse_args()
    symbols = [args.symbol] if args.symbol else list(SYMBOLS)
    t0 = time.time()
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA busy_timeout=30000")
    ensure_schema(conn)
    for sym in symbols:
        if args.only in (None, "funding"):
            n = fetch_funding(conn, sym)
            print(f"[{time.time()-t0:5.0f}s] funding {sym}: {n} rows", flush=True)
        if args.only in (None, "oi"):
            for period in ("1h", "5m"):
                n = fetch_oi(conn, sym, period)
                print(f"[{time.time()-t0:5.0f}s] OI {sym} {period}: {n} rows", flush=True)
        if args.only in (None, "sentiment"):
            for kind, path in (
                ("taker_ratio", "takerlongshortRatio"),
                ("global_ls_account", "globalLongShortAccountRatio"),
                ("top_ls_account", "topLongShortAccountRatio"),
                ("top_ls_position", "topLongShortPositionRatio"),
            ):
                n = fetch_sentiment(conn, sym, kind, path)
                print(f"[{time.time()-t0:5.0f}s] sentiment {sym} {kind}: {n} rows", flush=True)
    conn.execute(
        "INSERT OR REPLACE INTO meta (market, symbol, timeframe, first_ts_utc, last_ts_utc, rows, updated_at) "
        "VALUES ('fapi', 'ALL', 'meta', NULL, NULL, 0, ?)",
        (datetime.now(timezone.utc).isoformat(),),
    )
    conn.commit()
    conn.close()
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
