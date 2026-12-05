"""Safely reset local WeekendGridBot test state before an official run.

The reset is intentionally limited to exact bot-local runtime files.  The
canonical market database is a protected authoritative input and is never
modified by this script.

Usage:
  python scripts/reset_test_data.py             # preview only (default)
  python scripts/reset_test_data.py --dry-run   # preview only (compatibility)
  python scripts/reset_test_data.py --apply     # back up + remove exact bot files
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from weekend_grid_bot.process_lock import pid_is_running  # noqa: E402


BOT_DATA = ROOT / "weekend_grid_bot" / "data"
DB_PATH = ROOT / "data" / "market.db"
BACKUP_DIR = ROOT / "data" / "test_backup"

# Exact allowlist only.  Do not broaden this list with globs or directories.
CLEAR_FILES = (
    "sessions.jsonl",
    "events.jsonl",
    "state.json",
    "bot.pid",
    "heartbeat",
)


def bot_running() -> bool:
    """Fail closed unless an existing PID file is proven to name a dead owner."""
    pid_file = BOT_DATA / "bot.pid"
    if not pid_file.exists():
        return False
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        # An empty, partially-written, unreadable, or corrupt PID file may be
        # owned by a process that is still initializing.  Treat it as occupied
        # instead of deleting runtime state under an unknown owner.
        return True
    return pid_is_running(pid)


def _print_plan(backup: Path) -> None:
    print("将处理以下精确路径：")
    for name in CLEAR_FILES:
        path = BOT_DATA / name
        print(f"  - {path.relative_to(ROOT)}  (存在: {path.exists()})")
    print(f"  备份目录: {backup}")
    print(
        f"  - {DB_PATH.relative_to(ROOT)}: PROTECT_LOCAL，"
        "本脚本不会打开、DELETE、VACUUM、重建或写入该数据库"
    )


def _apply_file_reset(backup: Path) -> None:
    backup.mkdir(parents=True, exist_ok=False)
    for name in CLEAR_FILES:
        path = BOT_DATA / name
        if not path.exists():
            continue
        shutil.copy2(path, backup / name)
        path.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Safely reset WeekendGridBot local test state")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply",
        action="store_true",
        help="显式执行：先备份，再删除精确列出的 bot 本地状态文件",
    )
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="兼容旧命令；与默认行为相同，只预览不执行",
    )
    args = parser.parse_args(argv)

    if bot_running():
        print("[拒绝] bot.pid 对应进程仍在运行或锁所有者无法安全确认。请先停止 bot/确认锁状态，再重新执行。")
        return 1

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = BACKUP_DIR / stamp
    _print_plan(backup)

    if not args.apply:
        print("[预览] 未执行任何删除。需要显式 --apply 才会处理上述 bot 本地文件。")
        return 0

    _apply_file_reset(backup)
    print("[完成] 已备份并清除精确列出的 bot 本地测试状态。")
    print("[保护] data/market.db 未被修改。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
