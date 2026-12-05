"""Watchdog decision logic unit tests."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.watchdog import decide  # noqa: E402


def test_disabled_wins():
    assert decide(True, 999.0, True, 90) == "disabled"
    assert decide(False, None, True, 90) == "disabled"


def test_no_bot_is_intentional_stop():
    assert decide(False, None, False, 90) == "no-bot"
    assert decide(False, 5.0, False, 90) == "no-bot"


def test_healthy_within_timeout():
    assert decide(True, 10.0, False, 90) == "healthy"
    assert decide(True, 89.9, False, 90) == "healthy"


def test_stale_beyond_timeout():
    assert decide(True, 91.0, False, 90) == "stale"
    assert decide(True, None, False, 90) == "stale"  # 心跳文件丢失也视为卡死
