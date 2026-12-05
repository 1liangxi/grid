"""Deployment identity for a running controller process.

Two questions are impossible to answer after the fact from a live log: *which
code* was running, and *which configuration* it read.  The controller therefore
records a small identity block at process start:

* the Git commit the working tree was on (and whether tracked files differed
  from it),
* the SHA-256 of the configuration file it loaded,
* the PID and the wall-clock start time.

Only a digest of the configuration is recorded, never its contents: the file is
secret-bearing (webhook and exchange credentials) and must never reach the log.

Every probe here is best-effort.  A deployment identity is diagnostic, so a
missing `git` binary, a detached checkout or an unreadable config must degrade
to an explicit ``unknown`` marker instead of preventing the controller from
starting.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
UNKNOWN = "unknown"
_GIT_TIMEOUT_SECONDS = 5.0


def _git(args: list[str], cwd: Path | None = None) -> str | None:
    """Run one read-only git query, returning stripped stdout or ``None``.

    ``GIT_OPTIONAL_LOCKS=0`` keeps a live trading process from ever taking a
    Git index lock (or refreshing the index) as a side effect of reporting its
    own identity.
    """
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=str(cwd or ROOT),
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_SECONDS,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip()


def git_sha(cwd: Path | None = None) -> str:
    """Return the abbreviated HEAD commit, or ``unknown``."""
    sha = _git(["rev-parse", "--short=12", "HEAD"], cwd)
    if not sha or "\n" in sha:
        return UNKNOWN
    return sha


def git_dirty(cwd: Path | None = None) -> bool | None:
    """Whether tracked files differ from HEAD; ``None`` when unknowable.

    Untracked paths are deliberately excluded: this checkout accumulates
    ignored local state (``output/``, ``data/``, evidence scratch) that is not
    part of what was deployed.
    """
    status = _git(["status", "--porcelain", "--untracked-files=no"], cwd)
    if status is None:
        return None
    return bool(status)


def file_sha256(path: str | os.PathLike[str] | None) -> str:
    """SHA-256 of a file's bytes, or ``missing`` when it cannot be read."""
    if path is None:
        return "missing"
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return "missing"
    return digest.hexdigest()


def default_config_path() -> Path:
    return ROOT / "live_config.json"


# A running process executes one tree for its whole life, so the Git identity is
# resolved once per (cwd) per process: this keeps a live start honest and stops
# a test suite that builds many engines from shelling out for each one.
_GIT_IDENTITY_CACHE: dict[str, tuple[str, bool | None]] = {}


def reset_git_cache() -> None:
    """Drop the cached Git identity (tests only)."""
    _GIT_IDENTITY_CACHE.clear()


def _git_identity(cwd: Path | None) -> tuple[str, bool | None]:
    key = str(cwd or ROOT)
    cached = _GIT_IDENTITY_CACHE.get(key)
    if cached is None:
        cached = (git_sha(cwd), git_dirty(cwd))
        _GIT_IDENTITY_CACHE[key] = cached
    return cached


def deployment_identity(
    config_path: str | os.PathLike[str] | None = None,
    *,
    cwd: Path | None = None,
    started_utc: datetime | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the identity block stored in state and logged at startup.

    The returned mapping contains no secret material: the configuration is
    represented only by its file name and a SHA-256 digest.
    """
    path = Path(config_path) if config_path is not None else default_config_path()
    started = started_utc or now or datetime.now(timezone.utc)
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    sha, dirty = _git_identity(cwd)
    return {
        "git_sha": sha,
        "git_dirty": dirty,
        "config_file": path.name,
        "config_sha256": file_sha256(path),
        "pid": os.getpid(),
        "started_utc": started.isoformat(),
    }
