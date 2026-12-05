"""One-time migration: move strategy settings out of .env into settings.env.

Keeps sensitive credentials (.env) and readable settings (settings.env) apart.
Creates a backup at .env.bak before touching anything.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOT_DIR = ROOT / "weekend_grid_bot"
ENV = BOT_DIR / ".env"
SETTINGS = BOT_DIR / "settings.env"

SETTINGS_KEYS = {
    "GRID_LEVERAGE", "GRID_MARGIN_MODE", "GRID_MODE", "GRID_SIDE", "GRID_NOTIONAL",
    "GRID_RANGE_PCT", "GRID_LEVELS", "GRID_LOWER", "GRID_UPPER",
    "GRID_SKIP_BAND", "MAKER_FEE", "TAKER_FEE", "STOP_BUFFER",
    "SKIP_WEEKLY_GAIN_PCT", "SESSION_DAYS", "SESSION_START_HOUR",
    "SESSION_END_HOUR", "SESSION_SPAN_DAYS", "START_NOW",
    "SESSION_DURATION_HOURS", "FRESH_START", "EXIT_FLATTEN",
    "DRY_RUN", "LIVE_CONFIRM", "TICK_MS", "DASHBOARD_PORT",
    "GRID_FILL_MISSING", "GRID_FILL_OFFSET",
}


def main() -> None:
    if not ENV.exists():
        print(f"no {ENV}, nothing to do")
        return
    backup = BOT_DIR / ".env.bak"
    if not backup.exists():
        shutil.copy2(ENV, backup)
        print(f"backup -> {backup}")

    settings_lines: list[str] = ["# 策略设置（非敏感，可由看板读取/写入）"]
    kept: list[str] = []
    moved = 0
    for line in ENV.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            kept.append(line)
            continue
        key = stripped.partition("=")[0].strip()
        if key in SETTINGS_KEYS:
            settings_lines.append(line)
            moved += 1
        else:
            kept.append(line)

    if not moved:
        print("no settings keys found in .env; nothing moved")
        return

    ENV.write_text("\n".join(kept).rstrip() + "\n", encoding="utf-8")
    SETTINGS.write_text("\n".join(settings_lines).rstrip() + "\n", encoding="utf-8")
    print(f"moved {moved} keys -> {SETTINGS}")
    print(f".env now keeps: {[l.split('=')[0].strip() for l in kept if l.strip() and not l.strip().startswith('#') and '=' in l]}")


if __name__ == "__main__":
    main()
