from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from weekend_grid_bot import process_lock
from weekend_grid_bot.bot import acquire_lock


def test_two_stale_reclaimers_cannot_both_acquire() -> None:
    """Force both contenders to observe the same dead PID before recovery."""
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        lock = data_dir / "bot.pid"
        stale_pid = 424242
        lock.write_text(str(stale_pid), encoding="utf-8")

        barrier = threading.Barrier(2)
        seen_threads: set[int] = set()
        seen_guard = threading.Lock()
        real_read = process_lock._read_lock_owner

        def synchronized_read(path: Path) -> int:
            owner = real_read(path)
            thread_id = threading.get_ident()
            should_wait = False
            if Path(path) == lock and owner == stale_pid:
                with seen_guard:
                    if thread_id not in seen_threads:
                        seen_threads.add(thread_id)
                        should_wait = True
            if should_wait:
                barrier.wait(timeout=5)
            return owner

        outcomes: list[str] = []
        outcomes_guard = threading.Lock()

        def contender() -> None:
            try:
                acquire_lock(data_dir)
            except SystemExit:
                outcome = "blocked"
            else:
                outcome = "acquired"
            with outcomes_guard:
                outcomes.append(outcome)

        def running(pid: int) -> bool:
            return pid == os.getpid() or pid == process_lock.INCOMPLETE_LOCK_OWNER

        with (
            patch.object(process_lock, "_read_lock_owner", side_effect=synchronized_read),
            patch.object(process_lock, "pid_is_running", side_effect=running),
        ):
            first = threading.Thread(target=contender)
            second = threading.Thread(target=contender)
            first.start()
            second.start()
            first.join(timeout=10)
            second.join(timeout=10)

        assert not first.is_alive()
        assert not second.is_alive()
        assert sorted(outcomes) == ["acquired", "blocked"]
        assert lock.read_text(encoding="utf-8").strip() == str(os.getpid())
        assert not (data_dir / "bot.pid.reclaim").exists()


def test_existing_reclaim_token_fails_closed_before_pid_creation() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        reclaim = data_dir / "bot.pid.reclaim"
        reclaim.write_text("unknown-reclaimer", encoding="utf-8")

        with pytest.raises(SystemExit):
            acquire_lock(data_dir)

        assert not (data_dir / "bot.pid").exists()
        assert reclaim.exists()


def test_empty_pid_file_is_never_auto_reclaimed() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        lock = data_dir / "bot.pid"
        lock.write_text("", encoding="utf-8")

        with pytest.raises(SystemExit):
            acquire_lock(data_dir)

        assert lock.exists()
        assert lock.read_text(encoding="utf-8") == ""
