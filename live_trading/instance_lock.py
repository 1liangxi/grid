"""Cross-platform single-process guard acquired before exchange mutations.

The lock is also the **account's control token**, not just a startup guard. Two
processes can both believe they own an account: a watchdog that decided the
trading process was gone, and a supervisor restarting that process in the gap.
Observing the other process's lock is a race; *holding* the lock is not (audit
finding F06, 2026-09-17). So:

* the watchdog acquires this lock before it touches an account and releases it
  afterwards, which is what makes a restart in the gap impossible;
* the engine verifies on every mutation that the lock still names *its own* PID,
  and stops writing (latched, loudly) if it does not.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from weekend_grid_bot import process_lock


ROOT = Path(__file__).resolve().parents[1]


def _pid_is_running(pid: int) -> bool:
    return process_lock.pid_is_running(pid)


def lock_owner_pid(lock_path: str | os.PathLike[str]) -> int | None:
    """The PID recorded in a lock file, or `None` when it cannot be read."""
    try:
        raw = Path(lock_path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def lock_owned_by_us(lock_path: str | os.PathLike[str] | None) -> bool:
    """Whether this process is the recorded owner of `lock_path`."""
    if lock_path is None:
        return True
    owner = lock_owner_pid(lock_path)
    return owner is not None and owner == os.getpid()


@dataclass
class AccountControl:
    """A held account-control lock; `release()` gives the account back."""

    path: Path
    pid: int

    def release(self) -> None:
        try:
            owner = int(self.path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            owner = -1
        if owner == self.pid:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass


def acquire_account_control(lock_path: str | os.PathLike[str]) -> AccountControl | None:
    """Take the account for this process, or return `None` if somebody holds it.

    A *live* owner can never be displaced; a stale one is reclaimed through the
    shared dead-PID protocol. Returning `None` is the safe answer: the caller
    must not touch the account.
    """
    path = Path(lock_path)
    try:
        process_lock.acquire_pid_file_lock(path)
    except SystemExit:
        return None
    return AccountControl(path=path, pid=os.getpid())


class InstanceLock:
    def __init__(self, name: str = "live"):
        self.path = ROOT / "output" / f"{name}.lock"
        self.pid = os.getpid()
        self.acquired = False

    def acquire(self) -> "InstanceLock":
        """Acquire through the shared stale-lock-safe PID-file protocol."""
        try:
            process_lock.acquire_pid_file_lock(self.path)
        except SystemExit as exc:
            raise RuntimeError(
                f"could not acquire instance lock: {self.path}: {exc}"
            ) from exc
        self.acquired = True
        return self

    def acquire_with_path(self, path: str | os.PathLike[str]) -> "InstanceLock":
        """Acquire a specific lock path (used by tests and by recovery tools)."""
        self.path = Path(path)
        return self.acquire()

    def owned_by_us(self) -> bool:
        return self.acquired and lock_owned_by_us(self.path)

    def release(self) -> None:
        if not self.acquired:
            return
        try:
            owner = int(self.path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            owner = -1
        if owner == self.pid:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
        self.acquired = False

    def __enter__(self) -> "InstanceLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()
