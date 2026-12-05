"""Session scheduling tests: scheduled boundaries + immediate-start mode."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from weekend_grid_bot.bot import CN_TZ, immediate_session_end, next_session_boundaries  # noqa: E402


def dt(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=CN_TZ)


def test_scheduled_weekend():
    now = dt("2026-08-02 21:00")  # 周日晚上
    start, end = next_session_boundaries(now, [5, 6], 0, 0, span_days=2)
    assert start == dt("2026-08-01 00:00")  # 本周末已在运行（周六起，跨2天）
    assert end == dt("2026-08-03 00:00")  # 周一 00:00 结束


def test_scheduled_weekend_friday():
    now = dt("2026-07-31 12:00")  # 周五中午
    start, end = next_session_boundaries(now, [5, 6], 0, 0, span_days=2)
    assert start == dt("2026-08-01 00:00")
    assert end == dt("2026-08-03 00:00")


def test_weekend_after_end_waits_next_saturday():
    now = dt("2026-08-03 00:00")  # 周一 00:00：周末会话刚结束
    start, end = next_session_boundaries(now, [5, 6], 0, 0, span_days=2)
    assert start == dt("2026-08-08 00:00")
    assert end == dt("2026-08-10 00:00")


def test_scheduled_weekday():
    now = dt("2026-08-02 21:00")  # 周日 -> 下周一
    start, end = next_session_boundaries(now, [0, 1, 2, 3, 4], 0, 0, span_days=1)
    assert start == dt("2026-08-03 00:00")
    assert end == dt("2026-08-04 00:00")


def test_weekday_chains_no_skip():
    # 周一会话在周二 00:00 结束后，应无缝衔接周二会话（不再跳过周二）
    now = dt("2026-08-04 00:00")  # 周二 00:00（周一刚结束）
    start, end = next_session_boundaries(now, [0, 1, 2, 3, 4], 0, 0, span_days=1)
    assert start == dt("2026-08-04 00:00")
    assert end == dt("2026-08-05 00:00")


def test_immediate_duration():
    now = dt("2026-08-02 21:00")
    assert immediate_session_end(now, 2.0, 0) == dt("2026-08-02 23:00")
    assert immediate_session_end(now, 0.5, 0) == dt("2026-08-02 21:30")


def test_immediate_until_next_hour():
    now = dt("2026-08-02 21:00")
    # duration=0: 直到下一个 end_hour
    assert immediate_session_end(now, 0.0, 22) == dt("2026-08-02 22:00")
    assert immediate_session_end(now, 0.0, 0) == dt("2026-08-03 00:00")


if __name__ == "__main__":
    test_scheduled_weekend()
    test_scheduled_weekend_friday()
    test_weekend_after_end_waits_next_saturday()
    test_scheduled_weekday()
    test_weekday_chains_no_skip()
    test_immediate_duration()
    test_immediate_until_next_hour()
    print("test_session OK")
