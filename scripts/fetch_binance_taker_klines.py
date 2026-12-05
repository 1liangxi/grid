"""Fetch Binance USDT-margined futures 1h klines (with taker buy volume).

Source: Binance Vision monthly + current-month daily files.
Stores only the columns needed for causal taker-imbalance features:
open_time, OHLC, volume, count, taker_buy_volume, taker_buy_quote_volume.

Idempotent: dates already present for a symbol are skipped.  Missing monthly
files (for example before a symbol was listed) are ignored.

Usage:
  python scripts/fetch_binance_taker_klines.py [--start 2020-01] [--end 2026-07]
"""

from __future__ import annotations

import argparse
import io
import os
import sqlite3
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")
SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")
MONTHLY_BASE = "https://data.binance.vision/data/futures/um/monthly/klines"
DAILY_BASE = "https://data.binance.vision/data/futures/um/daily/klines"

COLUMNS = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_volume",
    "count",
    "taker_buy_volume",
    "taker_buy_quote_volume",
    "ignore",
]


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS binance_futures_klines (
            symbol TEXT NOT NULL,
            open_time INTEGER NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            close_time INTEGER,
            quote_volume REAL,
            count INTEGER,
            taker_buy_volume REAL,
            taker_buy_quote_volume REAL,
            ignore INTEGER,
            PRIMARY KEY (symbol, open_time)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_binance_futures_klines_lookup "
        "ON binance_futures_klines(symbol, open_time)"
    )


def existing_ranges(conn: sqlite3.Connection) -> dict[str, tuple[int | None, int | None]]:
    out = {}
    for (sym,) in conn.execute("SELECT DISTINCT symbol FROM binance_futures_klines"):
        row = conn.execute(
            "SELECT MIN(open_time), MAX(open_time) FROM binance_futures_klines WHERE symbol=?",
            (sym,),
        ).fetchone()
        out[sym] = (row[0], row[1])
    return out


def parse_zip(content: bytes) -> pd.DataFrame | None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
        name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        df = pd.read_csv(
            io.BytesIO(zf.read(name)),
            names=COLUMNS,
            header=0,
            dtype={"count": "Int64", "ignore": "Int64"},
        )
    except Exception as exc:  # pragma: no cover - diagnostic
        print(f"    failed to parse zip: {exc}", flush=True)
        return None
    # Drop a repeated header row if one ever appears.
    df = df[df["open_time"].astype(str).str.isdigit()]
    return df


def insert_df(conn: sqlite3.Connection, symbol: str, df: pd.DataFrame) -> int:
    if df is None or df.empty:
        return 0
    rows = []
    for r in df.itertuples(index=False):
        rows.append(
            (
                symbol,
                int(r.open_time),
                float(r.open),
                float(r.high),
                float(r.low),
                float(r.close),
                float(r.volume),
                int(r.close_time),
                float(r.quote_volume),
                int(r.count) if pd.notna(r.count) else None,
                float(r.taker_buy_volume),
                float(r.taker_buy_quote_volume),
                int(r.ignore) if pd.notna(r.ignore) else 0,
            )
        )
    conn.executemany(
        """
        INSERT OR REPLACE INTO binance_futures_klines (
            symbol, open_time, open, high, low, close, volume, close_time,
            quote_volume, count, taker_buy_volume, taker_buy_quote_volume, ignore
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def month_range(start_ym: str, end_ym: str):
    y0, m0 = [int(x) for x in start_ym.split("-")]
    y1, m1 = [int(x) for x in end_ym.split("-")]
    cur = date(y0, m0, 1)
    end = date(y1, m1, 1)
    while cur <= end:
        yield cur.strftime("%Y-%m")
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)


def daily_range_for_current_month() -> list[str]:
    # Daily files are complete only through the previous UTC day.  At Asia/Shanghai
    # time, the current UTC date is usually not available yet.
    today_utc = datetime.now(timezone.utc).date()
    out = []
    d = today_utc.replace(day=1)
    while d < today_utc:
        out.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


def fetch_one(session: requests.Session, url: str) -> bytes | None:
    try:
        resp = session.get(url, timeout=40)
    except requests.RequestException as exc:
        print(f"    request error {url}: {exc}", flush=True)
        return None
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.content


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2020-01")
    parser.add_argument("--end", default="2026-07")
    parser.add_argument("--skip-current-daily", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB)
    ensure_table(conn)
    ranges = existing_ranges(conn)
    session = requests.Session()
    session.headers.update(
        {"User-Agent": "Mozilla/5.0 (research; taker-kline-fetch)"}
    )

    t0 = time.time()
    for sym in SYMBOLS:
        sym_min, sym_max = ranges.get(sym, (None, None))
        inserted = 0
        nfiles = 0
        print(f"[{sym}] existing range={sym_min}..{sym_max}", flush=True)
        for ym in month_range(args.start, args.end):
            url = f"{MONTHLY_BASE}/{sym}/1h/{sym}-1h-{ym}.zip"
            content = fetch_one(session, url)
            if content is None:
                continue
            df = parse_zip(content)
            if df is None:
                continue
            # Filter to genuinely new rows; whole-file re-insert is harmless but
            # saves work when a month has already been loaded.
            if sym_min is not None and sym_max is not None:
                df = df[df["open_time"] > sym_max]
            n = insert_df(conn, sym, df)
            inserted += n
            nfiles += 1
            if n:
                print(f"  {ym}: {n} rows", flush=True)
        # Current partial month (daily).  The monthly file for current month is
        # not published until the month closes.
        if not args.skip_current_daily:
            for day in daily_range_for_current_month():
                url = f"{DAILY_BASE}/{sym}/1h/{sym}-1h-{day}.zip"
                content = fetch_one(session, url)
                if content is None:
                    continue
                df = parse_zip(content)
                if df is None:
                    continue
                if sym_max is not None:
                    df = df[df["open_time"] > sym_max]
                n = insert_df(conn, sym, df)
                inserted += n
                nfiles += 1
                if n:
                    print(f"  {day}: {n} rows", flush=True)
        new_min, new_max = conn.execute(
            "SELECT MIN(open_time), MAX(open_time) FROM binance_futures_klines WHERE symbol=?",
            (sym,),
        ).fetchone()
        rows = conn.execute(
            "SELECT COUNT(*) FROM binance_futures_klines WHERE symbol=?", (sym,)
        ).fetchone()[0]
        print(f"[{sym}] inserted={inserted} files={nfiles} rows={rows} "
              f"range={new_min}..{new_max}", flush=True)
    conn.close()
    print(f"done in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
