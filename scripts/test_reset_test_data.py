from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).with_name("reset_test_data.py")
SPEC = importlib.util.spec_from_file_location("reset_test_data", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
reset_test_data = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reset_test_data)


class ResetTestDataTests(unittest.TestCase):
    def _paths(self, root: Path) -> tuple[Path, Path, Path]:
        bot_data = root / "weekend_grid_bot" / "data"
        db_path = root / "data" / "market.db"
        backup_dir = root / "data" / "test_backup"
        bot_data.mkdir(parents=True)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return bot_data, db_path, backup_dir

    def test_pid_age_does_not_override_live_process_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bot_data, db_path, backup_dir = self._paths(root)
            (bot_data / "bot.pid").write_text("12345", encoding="utf-8")
            with (
                patch.object(reset_test_data, "ROOT", root),
                patch.object(reset_test_data, "BOT_DATA", bot_data),
                patch.object(reset_test_data, "DB_PATH", db_path),
                patch.object(reset_test_data, "BACKUP_DIR", backup_dir),
                patch.object(reset_test_data, "pid_is_running", return_value=True) as running,
            ):
                self.assertTrue(reset_test_data.bot_running())
                running.assert_called_once_with(12345)

    def test_empty_pid_file_blocks_reset_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bot_data, db_path, backup_dir = self._paths(root)
            (bot_data / "bot.pid").write_text("", encoding="utf-8")
            with (
                patch.object(reset_test_data, "ROOT", root),
                patch.object(reset_test_data, "BOT_DATA", bot_data),
                patch.object(reset_test_data, "DB_PATH", db_path),
                patch.object(reset_test_data, "BACKUP_DIR", backup_dir),
                patch.object(reset_test_data, "pid_is_running") as running,
            ):
                self.assertTrue(reset_test_data.bot_running())
                running.assert_not_called()

    def test_corrupt_pid_file_blocks_apply_without_deleting_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bot_data, db_path, backup_dir = self._paths(root)
            (bot_data / "bot.pid").write_text("not-a-pid", encoding="utf-8")
            state = bot_data / "state.json"
            state.write_text("keep", encoding="utf-8")
            with (
                patch.object(reset_test_data, "ROOT", root),
                patch.object(reset_test_data, "BOT_DATA", bot_data),
                patch.object(reset_test_data, "DB_PATH", db_path),
                patch.object(reset_test_data, "BACKUP_DIR", backup_dir),
            ):
                self.assertEqual(reset_test_data.main(["--apply"]), 1)
            self.assertTrue(state.exists())
            self.assertFalse(backup_dir.exists())

    def test_default_mode_is_preview_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bot_data, db_path, backup_dir = self._paths(root)
            state = bot_data / "state.json"
            state.write_text('{"seeded": true}', encoding="utf-8")
            db_bytes = b"authoritative-market-input"
            db_path.write_bytes(db_bytes)
            with (
                patch.object(reset_test_data, "ROOT", root),
                patch.object(reset_test_data, "BOT_DATA", bot_data),
                patch.object(reset_test_data, "DB_PATH", db_path),
                patch.object(reset_test_data, "BACKUP_DIR", backup_dir),
                patch.object(reset_test_data, "bot_running", return_value=False),
            ):
                self.assertEqual(reset_test_data.main([]), 0)
            self.assertTrue(state.exists())
            self.assertEqual(db_path.read_bytes(), db_bytes)
            self.assertFalse(backup_dir.exists())

    def test_apply_backs_up_exact_files_and_never_mutates_market_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bot_data, db_path, backup_dir = self._paths(root)
            state = bot_data / "state.json"
            events = bot_data / "events.jsonl"
            state.write_text('{"seeded": true}', encoding="utf-8")
            events.write_text('{"kind":"deploy"}\n', encoding="utf-8")
            db_bytes = b"authoritative-market-input"
            db_path.write_bytes(db_bytes)
            with (
                patch.object(reset_test_data, "ROOT", root),
                patch.object(reset_test_data, "BOT_DATA", bot_data),
                patch.object(reset_test_data, "DB_PATH", db_path),
                patch.object(reset_test_data, "BACKUP_DIR", backup_dir),
                patch.object(reset_test_data, "bot_running", return_value=False),
            ):
                self.assertEqual(reset_test_data.main(["--apply"]), 0)
            self.assertFalse(state.exists())
            self.assertFalse(events.exists())
            backups = list(backup_dir.iterdir())
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / "state.json").read_text(encoding="utf-8"), '{"seeded": true}')
            self.assertEqual((backups[0] / "events.jsonl").read_text(encoding="utf-8"), '{"kind":"deploy"}\n')
            self.assertEqual(db_path.read_bytes(), db_bytes)

    def test_running_bot_blocks_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bot_data, db_path, backup_dir = self._paths(root)
            state = bot_data / "state.json"
            state.write_text("keep", encoding="utf-8")
            with (
                patch.object(reset_test_data, "ROOT", root),
                patch.object(reset_test_data, "BOT_DATA", bot_data),
                patch.object(reset_test_data, "DB_PATH", db_path),
                patch.object(reset_test_data, "BACKUP_DIR", backup_dir),
                patch.object(reset_test_data, "bot_running", return_value=True),
            ):
                self.assertEqual(reset_test_data.main(["--apply"]), 1)
            self.assertTrue(state.exists())
            self.assertFalse(backup_dir.exists())


if __name__ == "__main__":
    unittest.main()
