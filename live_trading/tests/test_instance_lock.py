from __future__ import annotations

import os
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from live_trading import instance_lock
from weekend_grid_bot import process_lock


def test_live_instance_lock_two_stale_reclaimers_cannot_both_acquire(tmp_path: Path) -> None:
    """Exercise the actual LiveEngine lock wrapper through the stale-lock race."""
    with patch.object(instance_lock, "ROOT", tmp_path):
        lock_path = tmp_path / "output" / "live.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        stale_pid = 424242
        lock_path.write_text(str(stale_pid), encoding="utf-8")

        barrier = threading.Barrier(2)
        seen_threads: set[int] = set()
        seen_guard = threading.Lock()
        real_read = process_lock._read_lock_owner

        def synchronized_read(path: Path) -> int:
            owner = real_read(path)
            thread_id = threading.get_ident()
            should_wait = False
            if Path(path) == lock_path and owner == stale_pid:
                with seen_guard:
                    if thread_id not in seen_threads:
                        seen_threads.add(thread_id)
                        should_wait = True
            if should_wait:
                barrier.wait(timeout=5)
            return owner

        outcomes: list[str] = []
        outcomes_guard = threading.Lock()
        acquired: list[instance_lock.InstanceLock] = []

        def contender() -> None:
            guard = instance_lock.InstanceLock("live")
            try:
                guard.acquire()
            except RuntimeError:
                outcome = "blocked"
            else:
                outcome = "acquired"
                acquired.append(guard)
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
        assert lock_path.read_text(encoding="utf-8").strip() == str(os.getpid())
        assert not lock_path.with_name("live.lock.reclaim").exists()

        for guard in acquired:
            guard.release()
        assert not lock_path.exists()


def test_live_instance_lock_empty_pid_fails_closed(tmp_path: Path) -> None:
    with patch.object(instance_lock, "ROOT", tmp_path):
        lock_path = tmp_path / "output" / "live.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_text("", encoding="utf-8")

        with pytest.raises(RuntimeError, match="could not acquire instance lock"):
            instance_lock.InstanceLock("live").acquire()

        assert lock_path.exists()
        assert lock_path.read_text(encoding="utf-8") == ""
