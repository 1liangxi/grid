"""Decision-time scheduler for the live strategy."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


CN_TZ = timezone(timedelta(hours=8))
UTC_TZ = timezone.utc

GRID_START_CN = datetime(2020, 9, 20, 0, 0, tzinfo=CN_TZ)
THREE_DAY = timedelta(days=3)


def _cn_now(now: datetime) -> datetime:
    return now.astimezone(CN_TZ)


def next_btc_weekly(now: datetime) -> datetime:
    """Next Monday 00:00 Asia/Shanghai strictly after now."""
    cn = _cn_now(now)
    days_ahead = (0 - cn.weekday()) % 7
    candidate = (cn + timedelta(days=days_ahead)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    if candidate <= cn:
        candidate += timedelta(days=7)
    return candidate.astimezone(UTC_TZ)


def next_3d_session(now: datetime) -> datetime:
    """Next SOL/ETH 3-day session boundary strictly after now."""
    utc = now.astimezone(UTC_TZ)
    start_utc = GRID_START_CN.astimezone(UTC_TZ)
    delta = utc - start_utc
    periods = delta // THREE_DAY
    while start_utc + periods * THREE_DAY <= utc:
        periods += 1
    return start_utc + periods * THREE_DAY


def next_daily(now: datetime) -> datetime:
    """Next UTC daily close/evaluation time, 5 minutes after the day boundary."""
    utc = now.astimezone(UTC_TZ)
    candidate = utc.replace(hour=0, minute=5, second=0, microsecond=0)
    if candidate <= utc:
        candidate += timedelta(days=1)
    return candidate


def next_decisions(now: datetime | None = None) -> list[tuple[str, str, datetime]]:
    """Return upcoming decision events as (kind, coin, utc_time)."""
    now = now or datetime.now(timezone.utc)
    events = [
        ("grid", "BTC", next_btc_weekly(now)),
        ("grid", "ETH", next_3d_session(now)),
        ("grid", "SOL", next_3d_session(now)),
        ("trend", "ALL", next_daily(now)),
    ]
    return sorted(events, key=lambda x: x[2])


def due_events(now: datetime | None = None, tolerance: timedelta = timedelta(seconds=30)) -> list[tuple[str, str, datetime]]:
    now = now or datetime.now(timezone.utc)
    return [e for e in next_decisions(now) if e[2] - now <= tolerance]


def events_between(last: datetime, now: datetime) -> list[tuple[str, str, datetime]]:
    """Return scheduled events in (last, now]."""
    out: list[tuple[str, str, datetime]] = []
    for kind, coin in (
        ("grid", "BTC"),
        ("grid", "ETH"),
        ("grid", "SOL"),
        ("trend", "ALL"),
    ):
        if kind == "grid":
            if coin == "BTC":
                t = next_btc_weekly(last)
            else:
                t = next_3d_session(last)
        else:
            t = next_daily(last)
        while t <= now:
            if t > last:
                out.append((kind, coin, t))
            # advance one period beyond the returned time
            if kind == "grid":
                if coin == "BTC":
                    t += timedelta(days=7)
                else:
                    t += timedelta(days=3)
            else:
                t += timedelta(days=1)
    return sorted(out, key=lambda x: x[2])
