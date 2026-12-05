"""Cross-platform PID-file locking used by single-instance guards."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path


INCOMPLETE_LOCK_OWNER = -1
RECLAIM_SUFFIX = ".reclaim"


def pid_is_running(pid: int) -> bool:
    """Return whether a PID should block single-instance acquisition.

    ``INCOMPLETE_LOCK_OWNER`` represents an empty, partially-written, unreadable,
    or otherwise unparseable PID file.  Unknown ownership fails closed: a
    competing process must never unlink a lock merely because the creator has
    not finished writing its PID yet.
    """
    if pid == INCOMPLETE_LOCK_OWNER:
        return True
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        process_query_limited_information = 0x1000
        still_active = 259
        handle = ctypes.windll.kernel32.OpenProcess(
            process_query_limited_information, False, pid
        )
        if not handle:
            return ctypes.windll.kernel32.GetLastError() == 5
        try:
            exit_code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(
                handle, ctypes.byref(exit_code)
            ):
                return True
            return exit_code.value == still_active
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _read_lock_owner(lock: Path) -> int:
    try:
        raw = lock.read_text(encoding="utf-8").strip()
        if not raw:
            return INCOMPLETE_LOCK_OWNER
        return int(raw)
    except (OSError, ValueError):
        return INCOMPLETE_LOCK_OWNER


def _create_pid_file(lock: Path) -> None:
    """Create ``lock`` exclusively and durably publish this process PID."""
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(str(os.getpid()))
        stream.flush()
        os.fsync(stream.fileno())


def _create_reclaim_token(reclaim: Path) -> None:
    """Exclusively claim stale-lock recovery for one contender."""
    fd = os.open(reclaim, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(str(os.getpid()))
        stream.flush()
        os.fsync(stream.fileno())


def acquire_pid_file_lock(lock: Path) -> Path:
    """Acquire a PID file without the stale-lock ABA race.

    Normal creation is still ``O_EXCL``.  If an existing PID is positively
    known to be dead, recovery first acquires a sibling ``.reclaim`` token.
    Only that token holder may re-read and remove the stale lock.  Other
    contenders fail closed instead of acting on a stale observation, so one
    process can never delete a lock that another contender has just created.

    Empty/corrupt PID files and orphaned reclaim tokens intentionally require
    operator cleanup.  Availability is preferable to neither correctness nor
    single-instance safety here.
    """
    lock = Path(lock)
    lock.parent.mkdir(parents=True, exist_ok=True)
    reclaim = lock.with_name(lock.name + RECLAIM_SUFFIX)

    if reclaim.exists():
        raise SystemExit(f"单实例锁正在回收或状态未知: {reclaim}")

    try:
        _create_pid_file(lock)
        return lock
    except FileExistsError:
        pass

    owner = _read_lock_owner(lock)
    if pid_is_running(owner):
        if owner == INCOMPLETE_LOCK_OWNER:
            raise SystemExit("单实例锁所有者未知；拒绝自动回收")
        raise SystemExit(f"已有实例在运行 (pid={owner})")

    owns_reclaim = False
    try:
        try:
            _create_reclaim_token(reclaim)
            owns_reclaim = True
        except FileExistsError as exc:
            raise SystemExit("另一个进程正在回收旧单实例锁") from exc

        # The dead-PID observation made before acquiring the reclaim token is
        # no longer authoritative.  Re-read while holding the token before any
        # delete so a concurrent winner's newly-created lock is never removed.
        if lock.exists():
            current_owner = _read_lock_owner(lock)
            if pid_is_running(current_owner):
                if current_owner == INCOMPLETE_LOCK_OWNER:
                    raise SystemExit("单实例锁所有者未知；拒绝自动回收")
                raise SystemExit(f"已有实例在运行 (pid={current_owner})")
            lock.unlink()

        try:
            _create_pid_file(lock)
        except FileExistsError as exc:
            # A process that began normal O_EXCL acquisition before the reclaim
            # token appeared may legitimately win the path after stale removal.
            # Never delete that winner; simply concede acquisition.
            raise SystemExit("单实例锁已被另一个进程取得") from exc
        return lock
    finally:
        if owns_reclaim:
            reclaim.unlink(missing_ok=True)
