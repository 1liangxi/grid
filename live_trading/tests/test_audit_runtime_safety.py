from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live_trading.instance_lock import InstanceLock
from live_trading import run_live
from weekend_grid_bot.bot import acquire_lock as acquire_weekend_lock
from weekend_grid_bot.process_lock import INCOMPLETE_LOCK_OWNER, pid_is_running


class InstanceLockRaceTests(unittest.TestCase):
    def test_incomplete_lock_owner_fails_closed(self) -> None:
        self.assertTrue(pid_is_running(INCOMPLETE_LOCK_OWNER))

    def test_live_lock_does_not_unlink_fresh_empty_owner_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.lock"
            path.write_text("", encoding="ascii")
            lock = InstanceLock("audit-test")
            lock.path = path
            with self.assertRaises(RuntimeError):
                lock.acquire()
            self.assertTrue(path.exists())
            self.assertFalse(lock.acquired)

    def test_weekend_lock_does_not_unlink_fresh_empty_owner_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            path = data_dir / "bot.pid"
            path.write_text("", encoding="ascii")
            with self.assertRaises(SystemExit):
                acquire_weekend_lock(data_dir)
            self.assertTrue(path.exists())


class FullSnapshotSafetyTests(unittest.TestCase):
    def test_live_full_snapshot_is_rejected_before_config_or_exchange_setup(self) -> None:
        with patch.object(sys, "argv", ["run_live", "--live", "--full-snapshot"]):
            with self.assertRaises(SystemExit) as ctx:
                run_live.main()
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()

def test_clear_account_safety_latch_requires_live_flag() -> None:
    with patch.object(sys, "argv", ["run_live", "--clear-account-safety-latch"]):
        with unittest.TestCase().assertRaises(SystemExit) as ctx:
            run_live.main()
    assert ctx.exception.code == 2
