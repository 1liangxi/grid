from __future__ import annotations

import hashlib
import json
import os
import pickle
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analysis import db, events
from tools import dataset_inputs
from weekend_grid_bot.config import Config


class DataBoundaryTests(unittest.TestCase):
    @staticmethod
    def _create_market_db(path: Path, rows: list[tuple]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(db.SCHEMA)
            conn.executemany(
                "INSERT INTO candles "
                "(market, symbol, timeframe, ts_utc, open, high, low, close, volume) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                rows,
            )
            for market, symbol, timeframe in {
                (row[0], row[1], row[2]) for row in rows
            }:
                db._update_meta(conn, market, symbol, timeframe)
            conn.commit()
        finally:
            conn.close()

    def test_runtime_events_db_is_not_authoritative_market_db(self) -> None:
        root = Path(__file__).resolve().parents[1]
        market_db = (root / "data" / "market.db").resolve()
        runtime_db = (Config().data_dir / "events.db").resolve()
        self.assertNotEqual(runtime_db, market_db)
        self.assertNotEqual(Path(events.DB_PATH).resolve(), market_db)
        self.assertEqual(Path(events.DB_PATH).resolve(), runtime_db)

    def test_analysis_runtime_db_is_not_authoritative_market_db(self) -> None:
        root = Path(__file__).resolve().parents[1]
        market_db = (root / "data" / "market.db").resolve()
        runtime_db = (root / "output" / "analysis_market_cache.db").resolve()
        self.assertEqual(Path(db.CANONICAL_DB_PATH).resolve(), market_db)
        self.assertEqual(Path(db.DB_PATH).resolve(), runtime_db)
        self.assertNotEqual(Path(db.DB_PATH).resolve(), market_db)

    def test_canonical_market_db_connection_is_read_only_and_byte_stable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            canonical = Path(tmp) / "market.db"
            self._create_market_db(
                canonical,
                [("perp", "BTCUSDT", "15m", 1000, 1.0, 2.0, 0.5, 1.5, 10.0)],
            )
            before = canonical.read_bytes()
            before_sha = hashlib.sha256(before).hexdigest()

            with patch.object(db, "CANONICAL_DB_PATH", str(canonical)):
                conn = db.connect_canonical()
                try:
                    row = conn.execute("SELECT close FROM candles").fetchone()
                    self.assertEqual(float(row["close"]), 1.5)
                    with self.assertRaises(sqlite3.OperationalError):
                        conn.execute("CREATE TABLE forbidden_write(x INTEGER)")
                finally:
                    conn.close()

            self.assertEqual(canonical.read_bytes(), before)
            self.assertEqual(hashlib.sha256(canonical.read_bytes()).hexdigest(), before_sha)
            self.assertFalse(Path(str(canonical) + "-wal").exists())
            self.assertFalse(Path(str(canonical) + "-shm").exists())

    def test_incremental_update_writes_runtime_cache_and_preserves_canonical_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            canonical = root / "data" / "market.db"
            runtime = root / "output" / "analysis_market_cache.db"
            self._create_market_db(
                canonical,
                [("perp", "BTCUSDT", "15m", 1000, 1.0, 2.0, 0.5, 1.5, 10.0)],
            )
            before = canonical.read_bytes()
            before_sha = hashlib.sha256(before).hexdigest()
            fetched = [
                {
                    "ts_utc": 2000,
                    "open": 1.5,
                    "high": 2.5,
                    "low": 1.0,
                    "close": 2.0,
                    "volume": 11.0,
                }
            ]

            with (
                patch.object(db, "CANONICAL_DB_PATH", str(canonical)),
                patch.object(db, "RUNTIME_DB_PATH", str(runtime)),
                patch.object(db, "DB_PATH", str(runtime)),
                patch.object(db, "fetch_klines_binance", return_value=fetched),
            ):
                result = db.incremental_update(
                    "perp",
                    "15m",
                    start_ms=None,
                    end_ms=2001,
                    sleep=0,
                    max_batches=1,
                )
                self.assertEqual(result["start_ms"], 1001)
                self.assertEqual(result["fetched"], 1)
                self.assertTrue(runtime.exists())

                combined = db.load_candles("perp", "15m")
                self.assertEqual(len(combined), 2)
                self.assertEqual(float(combined.iloc[-1]["close"]), 2.0)
                self.assertEqual(db.latest_close("perp", "15m"), 2.0)

            self.assertEqual(canonical.read_bytes(), before)
            self.assertEqual(hashlib.sha256(canonical.read_bytes()).hexdigest(), before_sha)
            self.assertFalse(Path(str(canonical) + "-wal").exists())
            self.assertFalse(Path(str(canonical) + "-shm").exists())

    def test_runtime_overlay_wins_duplicate_timestamp_without_mutating_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            canonical = root / "data" / "market.db"
            runtime = root / "output" / "analysis_market_cache.db"
            self._create_market_db(
                canonical,
                [("perp", "BTCUSDT", "15m", 1000, 1.0, 2.0, 0.5, 1.5, 10.0)],
            )
            base_sha = hashlib.sha256(canonical.read_bytes()).hexdigest()

            with (
                patch.object(db, "CANONICAL_DB_PATH", str(canonical)),
                patch.object(db, "RUNTIME_DB_PATH", str(runtime)),
                patch.object(db, "DB_PATH", str(runtime)),
            ):
                conn = db.connect()
                try:
                    conn.execute(
                        "INSERT INTO candles "
                        "(market, symbol, timeframe, ts_utc, open, high, low, close, volume) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        ("perp", "BTCUSDT", "15m", 1000, 1.0, 3.0, 0.5, 2.5, 12.0),
                    )
                    db._update_meta(conn, "perp", "BTCUSDT", "15m")
                    conn.commit()
                finally:
                    conn.close()
                combined = db.load_candles("perp", "15m")

            self.assertEqual(len(combined), 1)
            self.assertEqual(float(combined.iloc[0]["close"]), 2.5)
            self.assertEqual(hashlib.sha256(canonical.read_bytes()).hexdigest(), base_sha)

    def test_recovered_dataset_requires_matching_manifest_and_is_not_modified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recovered = root / "recovered"
            recovered.mkdir()
            source = recovered / "ETHUSDT.pkl"
            payload = {"source": "canonical-recovered"}
            source.write_bytes(pickle.dumps(payload))
            before = source.read_bytes()
            digest = hashlib.sha256(before).hexdigest()
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"ETHUSDT": digest}), encoding="utf-8")
            env = {
                dataset_inputs.RECOVERED_DIR_ENV: str(recovered),
                dataset_inputs.RECOVERED_MANIFEST_ENV: str(manifest),
            }
            with patch.dict(os.environ, env, clear=True):
                loaded = dataset_inputs.load_authoritative_recovered("ETHUSDT")
            self.assertEqual(loaded, payload)
            self.assertEqual(source.read_bytes(), before)

    def test_bad_recovered_sha_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recovered = root / "recovered"
            recovered.mkdir()
            (recovered / "ETHUSDT.pkl").write_bytes(pickle.dumps({"x": 1}))
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"ETHUSDT": "0" * 64}), encoding="utf-8")
            env = {
                dataset_inputs.RECOVERED_DIR_ENV: str(recovered),
                dataset_inputs.RECOVERED_MANIFEST_ENV: str(manifest),
            }
            with patch.dict(os.environ, env, clear=True):
                with self.assertRaises(RuntimeError):
                    dataset_inputs.load_authoritative_recovered("ETHUSDT")

    def test_manifest_declared_missing_recovered_input_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recovered = root / "recovered"
            recovered.mkdir()
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"ETHUSDT": "1" * 64}), encoding="utf-8")
            env = {
                dataset_inputs.RECOVERED_DIR_ENV: str(recovered),
                dataset_inputs.RECOVERED_MANIFEST_ENV: str(manifest),
            }
            with patch.dict(os.environ, env, clear=True):
                with self.assertRaisesRegex(RuntimeError, "declared by manifest is missing"):
                    dataset_inputs.load_authoritative_recovered("ETHUSDT")

    def test_symbol_not_declared_by_manifest_may_use_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recovered = root / "recovered"
            recovered.mkdir()
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"ETHUSDT": "1" * 64}), encoding="utf-8")
            env = {
                dataset_inputs.RECOVERED_DIR_ENV: str(recovered),
                dataset_inputs.RECOVERED_MANIFEST_ENV: str(manifest),
            }
            with patch.dict(os.environ, env, clear=True):
                self.assertIsNone(dataset_inputs.load_authoritative_recovered("BTCUSDT"))


if __name__ == "__main__":
    unittest.main()
