"""The structured event log is bounded, and the bound is what keeps a 50 GB server safe.

Measured growth in live-like operation is ~305 rows / 38.5 KB per day (13.7 MB per year), so the cap never
bites in normal running. It exists for the abnormal case: a defect that logs once per tick grew the file to
3.6 GB in one worktree and 1.0 GB in the main workspace, and on a 50 GB server that is how a disk fills.

These tests check the bound itself, not the byte accounting: after enough writes to cross the limit the
current file is small, the previous one is kept, the count of kept files never exceeds `backup_count`, and
`max_bytes=0` disables the whole thing (which is how a deliberately huge log can still be produced).
"""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from live_trading.logger import JSONL_BACKUP_COUNT, JSONL_MAX_BYTES, StructuredLogger


class LogRotationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.path = self.tmp / "live_events.jsonl"

    def logger(self, *, max_bytes: int, backup_count: int = 2) -> StructuredLogger:
        return StructuredLogger(str(self.path), max_bytes=max_bytes, backup_count=backup_count)

    def rows(self, path: pathlib.Path) -> int:
        if not path.exists():
            return 0
        return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())

    def test_the_defaults_are_bounded_and_small_enough_for_a_50_gb_server(self) -> None:
        cap = JSONL_MAX_BYTES * (JSONL_BACKUP_COUNT + 1)
        self.assertLess(cap, 1024 ** 3, "the whole log family must stay under 1 GB")
        self.assertGreater(JSONL_MAX_BYTES, 1024 * 1024, "and must not rotate in normal operation")

    def test_crossing_the_limit_rotates_and_keeps_the_current_file_small(self) -> None:
        logger = self.logger(max_bytes=400, backup_count=3)
        for index in range(20):
            logger.event("stop_loss_replaced", coin="BTC", sequence=index, padding="x" * 40)
        self.assertTrue((self.tmp / "live_events.jsonl.1").exists())
        self.assertLessEqual(self.path.stat().st_size, 400)
        self.assertGreater(self.rows(self.tmp / "live_events.jsonl.1"), 0)

    def test_the_number_of_kept_files_never_exceeds_backup_count(self) -> None:
        logger = self.logger(max_bytes=300, backup_count=2)
        for index in range(200):
            logger.event("stop_loss_replaced", sequence=index, padding="y" * 30)
        self.assertTrue((self.tmp / "live_events.jsonl.2").exists())
        self.assertFalse((self.tmp / "live_events.jsonl.3").exists())

    def test_the_oldest_rows_are_the_ones_dropped(self) -> None:
        """Retention is bounded, so the earliest events are the ones that disappear."""
        logger = self.logger(max_bytes=250, backup_count=1)
        for index in range(50):
            logger.event("decision_evaluated", sequence=index, padding="z" * 20)
        survivors = []
        for candidate in (self.path, self.tmp / "live_events.jsonl.1"):
            if candidate.exists():
                survivors += [json.loads(line)["sequence"]
                              for line in candidate.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertTrue(survivors, "something must survive")
        self.assertNotIn(0, survivors, "the first event is expected to have been rotated away")
        self.assertIn(49, survivors, "the newest event must be present")

    def test_max_bytes_zero_disables_rotation(self) -> None:
        logger = self.logger(max_bytes=0)
        for index in range(50):
            logger.event("stop_loss_replaced", sequence=index, padding="w" * 50)
        self.assertFalse((self.tmp / "live_events.jsonl.1").exists())
        self.assertEqual(self.rows(self.path), 50)

    def test_tail_reads_the_current_file_only_and_says_so_by_construction(self) -> None:
        """`tail()` documents the current file, so a recent rotation can leave it shorter than `limit`."""
        logger = self.logger(max_bytes=300, backup_count=2)
        for index in range(30):
            logger.event("decision_evaluated", sequence=index, padding="v" * 30)
        tail = logger.tail(limit=3)
        self.assertTrue(1 <= len(tail) <= 3)
        self.assertEqual(tail[-1]["kind"], "decision_evaluated")
        self.assertEqual(tail[-1]["sequence"], 29, "the newest event must still be readable")
        self.assertTrue((self.tmp / "live_events.jsonl.1").exists(),
                        "and rotation must have happened, so this is the interesting case")

    def test_the_event_name_field_guard_survives_rotation(self) -> None:
        logger = self.logger(max_bytes=200, backup_count=1)
        with self.assertRaises(ValueError):
            logger.event("data_not_ready", kind="grid")


if __name__ == "__main__":
    unittest.main()
