"""Read-only, deterministic quality checks for replay market data."""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.replay_provenance import REPLAY_DB_TABLES, write_canonical_json


SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
DVOL_CURRENCIES = ("BTC", "ETH")
TABLE_INTERVAL_MS = {
    "candles": 60_000,
    "binance_futures_klines": 3_600_000,
    "funding": 28_800_000,
    "dvol": 86_400_000,
}


def _timestamp_ms(value: str) -> int:
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.astimezone(timezone.utc).timestamp() * 1000)


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def _series_stats(
    connection: sqlite3.Connection,
    table: str,
    timestamp_column: str,
    where: str,
    params: tuple[Any, ...],
    key_columns: tuple[str, ...],
    coverage_start: int,
    coverage_end: int,
    coverage_tolerance: int,
    expected_series: set[tuple[Any, ...]] | None = None,
) -> dict[str, Any]:
    key_sql = ", ".join(f'"{column}"' for column in key_columns)
    group_sql = f"{key_sql}, \"{timestamp_column}\"" if key_sql else f'"{timestamp_column}"'
    duplicate_count = connection.execute(
        f'SELECT COUNT(*) FROM (SELECT {group_sql} FROM "{table}" WHERE {where} GROUP BY {group_sql} HAVING COUNT(*) > 1)',
        params,
    ).fetchone()[0]
    non_monotonic = 0
    previous_by_key: dict[tuple[Any, ...], Any] = {}
    for row in connection.execute(
        f'SELECT {key_sql + ", " if key_sql else ""}"{timestamp_column}" FROM "{table}" WHERE {where} ORDER BY {key_sql + ", " if key_sql else ""}rowid', params
    ):
        key = tuple(row[:-1])
        value = row[-1]
        if key in previous_by_key and value < previous_by_key[key]:
            non_monotonic += 1
        previous_by_key[key] = value
    maximum_gap = 0
    large_gap_count = 0
    expected = TABLE_INTERVAL_MS[table]
    previous_by_key = {}
    for row in connection.execute(
        f'SELECT {key_sql + ", " if key_sql else ""}"{timestamp_column}" FROM "{table}" WHERE {where} ORDER BY {key_sql + ", " if key_sql else ""}"{timestamp_column}", rowid', params
    ):
        key = tuple(row[:-1])
        value = row[-1]
        if key in previous_by_key:
            gap = int(value) - int(previous_by_key[key])
            if gap > maximum_gap:
                maximum_gap = gap
            if gap > expected:
                large_gap_count += 1
        previous_by_key[key] = value
    count, minimum, maximum = connection.execute(
        f'SELECT COUNT(*), MIN("{timestamp_column}"), MAX("{timestamp_column}") FROM "{table}" WHERE {where}',
        params,
    ).fetchone()
    coverage_rows = connection.execute(
        f'SELECT {key_sql + ", " if key_sql else ""}MIN("{timestamp_column}"), MAX("{timestamp_column}") FROM "{table}" WHERE {where} GROUP BY {key_sql or "1"}',
        params,
    ).fetchall()
    actual_series = {
        tuple(row[: len(key_columns)]) for row in coverage_rows
    } if key_columns else {()}
    required_series = set(expected_series or actual_series)
    missing_series = sorted(required_series - actual_series, key=lambda item: tuple(map(str, item)))
    covered = (
        bool(coverage_rows)
        and not missing_series
        and all(
            int(row[-2]) <= coverage_start + coverage_tolerance
            and int(row[-1]) >= coverage_end
            for row in coverage_rows
        )
    )
    coverage_detail = [
        {
            **{column: row[index] for index, column in enumerate(key_columns)},
            "min_timestamp": row[-2],
            "max_timestamp": row[-1],
            "covered": bool(
                int(row[-2]) <= coverage_start + coverage_tolerance
                and int(row[-1]) >= coverage_end
            ),
        }
        for row in coverage_rows
    ]
    return {
        "row_count": int(count),
        "min_timestamp": minimum,
        "max_timestamp": maximum,
        "duplicate_timestamp_groups": int(duplicate_count),
        "non_monotonic_transitions": int(non_monotonic),
        "large_gap_count": int(large_gap_count),
        "max_gap_ms": int(maximum_gap),
        "series_count": len(coverage_rows),
        "expected_series_count": len(required_series),
        "missing_expected_series": [list(item) for item in missing_series],
        "required_window_covered": covered,
        "series_coverage": coverage_detail,
    }


def _ohlc_invalid_count(
    connection: sqlite3.Connection,
    table: str,
    where: str,
    params: tuple[Any, ...],
) -> int:
    return int(
        connection.execute(
            f'''SELECT COUNT(*) FROM "{table}"
                WHERE {where} AND (
                    open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL
                    OR open <= 0 OR high <= 0 OR low <= 0 OR close <= 0
                    OR high < low
                    OR open < low OR open > high
                    OR close < low OR close > high
                )''',
            params,
        ).fetchone()[0]
    )


def build_data_quality(
    db_path: str | Path,
    *,
    replay_start: str,
    replay_end: str,
    logical_db_id: str = "data/market.db",
) -> dict[str, Any]:
    """Run deterministic checks against a read-only SQLite snapshot."""

    start_ms = _timestamp_ms(replay_start)
    end_ms = _timestamp_ms(replay_end)
    warmup_start_ms = start_ms - 240 * 86_400_000
    path = Path(db_path)
    result: dict[str, Any] = {
        "schema_version": "1.0",
        "db_logical_id": logical_db_id,
        "replay_start": replay_start,
        "replay_end": replay_end,
        "timezone": "UTC",
        "checks_performed": [
            "duplicate_timestamps",
            "non_monotonic_timestamps",
            "large_candle_gaps",
            "ohlc_validity",
            "required_window_coverage",
            "funding_and_dvol_coverage",
            "expected_series_presence",
        ],
        "tables": [],
        "status": "fail",
    }
    if not path.is_file():
        result["error"] = "database_missing"
        return result
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        result["error"] = type(exc).__name__
        return result

    try:
        table_results: list[dict[str, Any]] = []
        for table, timestamp_column in REPLAY_DB_TABLES:
            if not _table_exists(connection, table):
                table_results.append({"table": table, "status": "missing"})
                continue
            if table == "candles":
                where = "market='perp' AND timeframe='1m' AND symbol IN (?,?,?) AND ts_utc BETWEEN ? AND ?"
                params: tuple[Any, ...] = (*SYMBOLS, start_ms - 86_400_000, end_ms)
            elif table == "binance_futures_klines":
                where = "symbol IN (?,?,?) AND open_time BETWEEN ? AND ?"
                params = (*SYMBOLS, warmup_start_ms, end_ms)
            elif table == "funding":
                where = "symbol IN (?,?,?) AND funding_time BETWEEN ? AND ?"
                params = (*SYMBOLS, warmup_start_ms, end_ms)
            else:
                where = "currency IN ('BTC','ETH') AND ts_utc BETWEEN ? AND ?"
                params = (warmup_start_ms, end_ms)
            key_columns = (
                ("symbol",)
                if table in {"candles", "binance_futures_klines", "funding"}
                else ("currency",)
            )
            expected_series = (
                {(symbol,) for symbol in SYMBOLS}
                if key_columns == ("symbol",)
                else {(currency,) for currency in DVOL_CURRENCIES}
            )
            coverage_start = start_ms - 86_400_000 if table == "candles" else warmup_start_ms
            tolerance = TABLE_INTERVAL_MS[table] if table == "funding" else 0
            stats = _series_stats(
                connection,
                table,
                timestamp_column,
                where,
                params,
                key_columns,
                coverage_start,
                end_ms,
                tolerance,
                expected_series,
            )
            stats.update(
                {
                    "table": table,
                    "timestamp_column": timestamp_column,
                    "status": "ok",
                    "ohlc_invalid_rows": (
                        _ohlc_invalid_count(connection, table, where, params)
                        if table in {"candles", "binance_futures_klines"}
                        else 0
                    ),
                }
            )
            table_results.append(stats)
        result["tables"] = table_results
        failures = []
        gaps = []
        for item in table_results:
            if item.get("status") != "ok":
                failures.append(item["table"])
            if item.get("duplicate_timestamp_groups", 0):
                failures.append(item["table"] + ":duplicate_timestamps")
            if item.get("non_monotonic_transitions", 0):
                gaps.append(item["table"] + ":non_monotonic")
            if item.get("ohlc_invalid_rows", 0):
                failures.append(item["table"] + ":ohlc")
            if item.get("large_gap_count", 0):
                gaps.append(item["table"])
            if not item.get("required_window_covered", False):
                gaps.append(item["table"] + ":coverage")
        result["failed_checks"] = sorted(set(failures))
        result["known_gaps"] = sorted(set(gaps))
        result["status"] = "fail" if failures else "accepted_with_known_gaps" if gaps else "pass"
    finally:
        connection.close()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_data_quality(args.db, replay_start=args.start, replay_end=args.end)
    write_canonical_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return 0 if result["status"] != "fail" else 2


if __name__ == "__main__":
    raise SystemExit(main())
