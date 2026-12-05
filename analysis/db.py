"""SQLite market data: immutable canonical base + mutable dashboard cache.

``data/market.db`` is an authoritative local input snapshot.  This module never
opens it writable.  Dashboard imports and incremental Binance updates go to the
separate generated cache at ``output/analysis_market_cache.db``.  Read helpers
overlay that append-only cache on top of the canonical base so the dashboard can
see fresh data without changing the canonical database identity.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests


log = logging.getLogger("analysis.db")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
OUTPUT_DIR = os.path.join(ROOT, "output")
CANONICAL_DB_PATH = os.path.join(DATA_DIR, "market.db")
RUNTIME_DB_PATH = os.path.join(OUTPUT_DIR, "analysis_market_cache.db")
# Backwards-compatible name for callers that need a writable connection.
# It intentionally no longer points at the canonical market snapshot.
DB_PATH = RUNTIME_DB_PATH

BINANCE_KLINE_URLS = {
    "spot": "https://api.binance.com/api/v3/klines",
    "perp": "https://fapi.binance.com/fapi/v1/klines",
}
SYMBOL = "BTCUSDT"

CN_TZ = timezone(timedelta(hours=8))

# existing CSVs -> (market, timeframe)
CSV_SERIES = {
    "btc_15m.csv": ("spot", "15m"),
    "btc_perp_15m.csv": ("perp", "15m"),
    "btc_perp_5m.csv": ("perp", "5m"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
  market    TEXT NOT NULL,
  symbol    TEXT NOT NULL,
  timeframe TEXT NOT NULL,
  ts_utc    INTEGER NOT NULL,
  open      REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY (market, symbol, timeframe, ts_utc)
);
CREATE INDEX IF NOT EXISTS idx_candles_lookup
  ON candles(market, symbol, timeframe, ts_utc);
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

_EMPTY_CANDLES = ["ts_utc", "open", "high", "low", "close", "volume"]


def _readonly_uri(path: str, *, immutable: bool) -> str:
    uri = Path(path).resolve().as_uri()
    suffix = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    return uri + suffix


def connect_readonly(path: str, *, immutable: bool = False) -> sqlite3.Connection:
    """Open an existing SQLite DB without permitting file mutation."""
    conn = sqlite3.connect(_readonly_uri(path, immutable=immutable), uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def connect_canonical() -> sqlite3.Connection:
    """Open the authoritative market snapshot strictly read-only/immutable."""
    return connect_readonly(CANONICAL_DB_PATH, immutable=True)


def connect() -> sqlite3.Connection:
    """Open the generated dashboard cache for writes.

    Historical callers used ``connect()`` for both reads and writes.  Keeping
    the name avoids a broad API migration while moving every mutable operation
    away from ``data/market.db``.
    """
    parent = os.path.dirname(DB_PATH)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    conn.executescript(SCHEMA)
    return conn


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name=?",
        (name,),
    ).fetchone()
    return row is not None


def _open_existing_readonly(path: str, *, immutable: bool) -> sqlite3.Connection | None:
    if not os.path.exists(path):
        return None
    return connect_readonly(path, immutable=immutable)


def _load_raw_candles(
    path: str,
    market: str,
    timeframe: str,
    symbol: str,
    *,
    immutable: bool,
) -> pd.DataFrame:
    conn = _open_existing_readonly(path, immutable=immutable)
    if conn is None:
        return pd.DataFrame(columns=_EMPTY_CANDLES)
    try:
        if not _table_exists(conn, "candles"):
            return pd.DataFrame(columns=_EMPTY_CANDLES)
        return pd.read_sql_query(
            "SELECT ts_utc, open, high, low, close, volume FROM candles "
            "WHERE market=? AND symbol=? AND timeframe=? ORDER BY ts_utc",
            conn,
            params=(market, symbol, timeframe),
        )
    finally:
        conn.close()


def _iso_to_ms(series: pd.Series) -> pd.Series:
    ts = pd.to_datetime(series, utc=True)
    return ts.astype("int64") // 10**6


def import_csv(
    csv_path: str,
    market: str,
    timeframe: str,
    symbol: str = SYMBOL,
    conn: sqlite3.Connection | None = None,
) -> int:
    """Import a kline CSV into the mutable runtime cache via upsert."""
    df = pd.read_csv(csv_path, parse_dates=["ts_utc"])
    if df.empty:
        return 0
    df = df.sort_values("ts_utc")
    rows = list(
        zip(
            [market] * len(df),
            [symbol] * len(df),
            [timeframe] * len(df),
            _iso_to_ms(df["ts_utc"]).tolist(),
            df["open"].tolist(),
            df["high"].tolist(),
            df["low"].tolist(),
            df["close"].tolist(),
            df["volume"].tolist(),
        )
    )
    own = conn is None
    conn = conn or connect()
    try:
        for i in range(0, len(rows), 5000):
            conn.executemany(
                "INSERT OR REPLACE INTO candles "
                "(market, symbol, timeframe, ts_utc, open, high, low, close, volume) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                rows[i : i + 5000],
            )
        _update_meta(conn, market, symbol, timeframe)
        conn.commit()
    finally:
        if own:
            conn.close()
    return len(rows)


def _update_meta(conn: sqlite3.Connection, market: str, symbol: str, timeframe: str) -> None:
    row = conn.execute(
        "SELECT MIN(ts_utc) AS mn, MAX(ts_utc) AS mx, COUNT(*) AS n "
        "FROM candles WHERE market=? AND symbol=? AND timeframe=?",
        (market, symbol, timeframe),
    ).fetchone()
    conn.execute(
        "INSERT OR REPLACE INTO meta "
        "(market, symbol, timeframe, first_ts_utc, last_ts_utc, rows, updated_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (
            market,
            symbol,
            timeframe,
            row["mn"],
            row["mx"],
            row["n"],
            datetime.now(CN_TZ).isoformat(timespec="seconds"),
        ),
    )


def load_candles(
    market: str,
    timeframe: str,
    symbol: str = SYMBOL,
    conn: sqlite3.Connection | None = None,
) -> pd.DataFrame:
    """Return canonical candles overlaid with the mutable runtime delta.

    ``conn`` is retained for compatibility and represents additional runtime
    rows only; the canonical snapshot is still opened independently read-only.
    Runtime rows win on an identical timestamp.
    """
    canonical = _load_raw_candles(
        CANONICAL_DB_PATH, market, timeframe, symbol, immutable=True
    )
    if conn is None:
        runtime = _load_raw_candles(DB_PATH, market, timeframe, symbol, immutable=False)
    elif _table_exists(conn, "candles"):
        runtime = pd.read_sql_query(
            "SELECT ts_utc, open, high, low, close, volume FROM candles "
            "WHERE market=? AND symbol=? AND timeframe=? ORDER BY ts_utc",
            conn,
            params=(market, symbol, timeframe),
        )
    else:
        runtime = pd.DataFrame(columns=_EMPTY_CANDLES)

    frames = []
    if not canonical.empty:
        canonical = canonical.copy()
        canonical["_runtime"] = 0
        frames.append(canonical)
    if not runtime.empty:
        runtime = runtime.copy()
        runtime["_runtime"] = 1
        frames.append(runtime)
    if not frames:
        return pd.DataFrame(columns=_EMPTY_CANDLES + ["ts_cn"])

    df = pd.concat(frames, ignore_index=True)
    df = (
        df.sort_values(["ts_utc", "_runtime"])
        .drop_duplicates(subset=["ts_utc"], keep="last")
        .drop(columns=["_runtime"])
        .sort_values("ts_utc")
        .reset_index(drop=True)
    )
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df


def _meta_rows(path: str, *, immutable: bool) -> dict[tuple[str, str, str], dict]:
    conn = _open_existing_readonly(path, immutable=immutable)
    if conn is None:
        return {}
    try:
        if not _table_exists(conn, "candles"):
            return {}
        updated: dict[tuple[str, str, str], str | None] = {}
        if _table_exists(conn, "meta"):
            for row in conn.execute(
                "SELECT market, symbol, timeframe, updated_at FROM meta"
            ).fetchall():
                updated[(row["market"], row["symbol"], row["timeframe"])] = row["updated_at"]
        rows = conn.execute(
            "SELECT market, symbol, timeframe, MIN(ts_utc) AS mn, "
            "MAX(ts_utc) AS mx, COUNT(*) AS n FROM candles "
            "GROUP BY market, symbol, timeframe"
        ).fetchall()
        out: dict[tuple[str, str, str], dict] = {}
        for row in rows:
            key = (row["market"], row["symbol"], row["timeframe"])
            out[key] = {
                "market": row["market"],
                "symbol": row["symbol"],
                "timeframe": row["timeframe"],
                "first_ts_utc": row["mn"],
                "last_ts_utc": row["mx"],
                "rows": row["n"],
                "updated_at": updated.get(key),
            }
        return out
    finally:
        conn.close()


def _unique_row_count_if_overlap(
    market: str,
    timeframe: str,
    symbol: str,
    canonical_meta: dict,
    runtime_meta: dict,
) -> int:
    if runtime_meta["first_ts_utc"] > canonical_meta["last_ts_utc"]:
        return int(canonical_meta["rows"]) + int(runtime_meta["rows"])
    canonical = _load_raw_candles(
        CANONICAL_DB_PATH, market, timeframe, symbol, immutable=True
    )
    runtime = _load_raw_candles(DB_PATH, market, timeframe, symbol, immutable=False)
    return len(set(canonical["ts_utc"].tolist()) | set(runtime["ts_utc"].tolist()))


def list_series(conn: sqlite3.Connection | None = None) -> list[dict]:
    """List the effective canonical+runtime series metadata."""
    canonical = _meta_rows(CANONICAL_DB_PATH, immutable=True)
    if conn is None:
        runtime = _meta_rows(DB_PATH, immutable=False)
    elif _table_exists(conn, "candles"):
        rows = conn.execute(
            "SELECT market, symbol, timeframe, MIN(ts_utc) AS mn, "
            "MAX(ts_utc) AS mx, COUNT(*) AS n FROM candles "
            "GROUP BY market, symbol, timeframe"
        ).fetchall()
        runtime = {
            (row["market"], row["symbol"], row["timeframe"]): {
                "market": row["market"],
                "symbol": row["symbol"],
                "timeframe": row["timeframe"],
                "first_ts_utc": row["mn"],
                "last_ts_utc": row["mx"],
                "rows": row["n"],
                "updated_at": None,
            }
            for row in rows
        }
    else:
        runtime = {}

    keys = sorted(set(canonical) | set(runtime))
    combined: list[dict] = []
    for key in keys:
        base = canonical.get(key)
        delta = runtime.get(key)
        if base is None:
            combined.append(dict(delta))
            continue
        if delta is None:
            combined.append(dict(base))
            continue
        market, symbol, timeframe = key
        combined.append(
            {
                "market": market,
                "symbol": symbol,
                "timeframe": timeframe,
                "first_ts_utc": min(base["first_ts_utc"], delta["first_ts_utc"]),
                "last_ts_utc": max(base["last_ts_utc"], delta["last_ts_utc"]),
                "rows": _unique_row_count_if_overlap(
                    market, timeframe, symbol, base, delta
                ),
                "updated_at": delta.get("updated_at") or base.get("updated_at"),
            }
        )
    return combined


def series_meta(
    market: str,
    timeframe: str,
    symbol: str = SYMBOL,
    conn: sqlite3.Connection | None = None,
) -> dict | None:
    for row in list_series(conn=conn):
        if (
            row["market"] == market
            and row["symbol"] == symbol
            and row["timeframe"] == timeframe
        ):
            return row
    return None


def _latest_row(path: str, market: str, timeframe: str, symbol: str, *, immutable: bool):
    conn = _open_existing_readonly(path, immutable=immutable)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "candles"):
            return None
        return conn.execute(
            "SELECT ts_utc, close FROM candles WHERE market=? AND symbol=? AND timeframe=? "
            "ORDER BY ts_utc DESC LIMIT 1",
            (market, symbol, timeframe),
        ).fetchone()
    finally:
        conn.close()


def latest_close(market: str, timeframe: str, symbol: str = SYMBOL) -> float | None:
    """Return the newest close across canonical base and runtime delta."""
    base = _latest_row(
        CANONICAL_DB_PATH, market, timeframe, symbol, immutable=True
    )
    delta = _latest_row(DB_PATH, market, timeframe, symbol, immutable=False)
    if base is None and delta is None:
        return None
    if base is None:
        return float(delta["close"])
    if delta is None:
        return float(base["close"])
    winner = delta if int(delta["ts_utc"]) >= int(base["ts_utc"]) else base
    return float(winner["close"])


def fetch_klines_binance(
    market: str,
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    sleep: float = 0.15,
    max_batches: int | None = None,
) -> list[dict]:
    """Fetch klines from Binance public API (paginated, retried)."""
    if market not in BINANCE_KLINE_URLS:
        raise ValueError(f"unsupported Binance market: {market}")
    out: list[dict] = []
    cur = start_ms
    batches = 0
    while cur < end_ms:
        if max_batches is not None and batches >= max_batches:
            break
        params = {
            "symbol": symbol,
            "interval": interval,
            "startTime": cur,
            "endTime": end_ms,
            "limit": 1000,
        }
        data = None
        for attempt in range(6):
            try:
                r = requests.get(BINANCE_KLINE_URLS[market], params=params, timeout=20)
                r.raise_for_status()
                data = r.json()
                break
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "Binance kline fetch retry %d for %s %s: %s",
                    attempt + 1,
                    symbol,
                    interval,
                    exc,
                )
                time.sleep(2 * (attempt + 1))
        if data is None:
            raise RuntimeError(f"failed to fetch {symbol} {interval} klines")
        if not data:
            break
        for k in data:
            out.append(
                {
                    "ts_utc": int(k[0]),
                    "open": float(k[1]),
                    "high": float(k[2]),
                    "low": float(k[3]),
                    "close": float(k[4]),
                    "volume": float(k[5]),
                }
            )
        cur = data[-1][0] + 1
        if len(data) < 1000:
            break
        batches += 1
        time.sleep(sleep)
    return out


def incremental_update(
    market: str,
    timeframe: str,
    symbol: str = SYMBOL,
    start_ms: int | None = None,
    end_ms: int | None = None,
    conn: sqlite3.Connection | None = None,
    sleep: float = 0.15,
    max_batches: int | None = None,
) -> dict:
    """Fetch new candles and upsert only into the generated runtime cache."""
    own = conn is None
    conn = conn or connect()
    try:
        meta = series_meta(market, timeframe, symbol)
        now_ms = int(datetime.now(CN_TZ).timestamp() * 1000)
        end_ms = end_ms or now_ms
        if start_ms is None:
            start_ms = (meta["last_ts_utc"] + 1) if meta else int(
                datetime(2025, 12, 20, tzinfo=CN_TZ).timestamp() * 1000
            )
        cur = start_ms
        fetched = 0
        batches = 0
        while cur < end_ms:
            if max_batches is not None and batches >= max_batches:
                break
            batch = fetch_klines_binance(
                market, symbol, timeframe, cur, end_ms, max_batches=1, sleep=0
            )
            if not batch:
                break
            conn.executemany(
                "INSERT OR REPLACE INTO candles "
                "(market, symbol, timeframe, ts_utc, open, high, low, close, volume) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (market, symbol, timeframe, r["ts_utc"], r["open"], r["high"], r["low"], r["close"], r["volume"])
                    for r in batch
                ],
            )
            _update_meta(conn, market, symbol, timeframe)
            conn.commit()
            fetched += len(batch)
            cur = batch[-1]["ts_utc"] + 1
            batches += 1
            time.sleep(sleep)
        return {
            "market": market,
            "timeframe": timeframe,
            "fetched": fetched,
            "batches": batches,
            "start_ms": start_ms,
            "end_ms": end_ms,
        }
    finally:
        if own:
            conn.close()


def ensure_imported(conn: sqlite3.Connection | None = None) -> list[str]:
    """Seed missing series into the runtime cache only when no base exists."""
    runtime_conn = conn
    own = False
    imported: list[str] = []
    try:
        for fname, (market, timeframe) in CSV_SERIES.items():
            if series_meta(market, timeframe) is not None:
                continue
            path = os.path.join(DATA_DIR, fname)
            if not os.path.exists(path):
                continue
            if runtime_conn is None:
                runtime_conn = connect()
                own = True
            cnt = import_csv(path, market, timeframe, conn=runtime_conn)
            imported.append(f"{market}/{timeframe}:{cnt}")
        return imported
    finally:
        if own and runtime_conn is not None:
            runtime_conn.close()


def update_all(conn: sqlite3.Connection | None = None) -> list[dict]:
    """Incrementally update every configured series into the runtime cache."""
    out = []
    for (market, timeframe) in CSV_SERIES.values():
        out.append(incremental_update(market, timeframe, conn=conn))
    return out


if __name__ == "__main__":
    imported = ensure_imported()
    print("imported:", imported or "nothing (canonical/cache already populated)")
    for s in list_series():
        print(s)
