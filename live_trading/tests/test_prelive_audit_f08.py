"""F08: the ETH semantic rebuild must stay runnable as the frozen cache ages.

The frozen cache ends 2026-08-07. The rebuild evaluates the cache pipeline one
hour before each missing session start and needs ~96 hourly bars behind each of
them, but the snapshot only fetched a single capped 1,500-bar page (~62 days).
The audit's H probe: with history frozen in August and the decision advanced to
November, the earliest missing session had no data and the grid was refused --
permanently, because nothing about a restart changes a frozen file.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from live_trading import signals
from live_trading.data_guard import ETH_SEMANTIC_HOURLY_BARS, LiveDataGuard
from live_trading.signals import (
    ETH_SEMANTIC_MIN_HOURLY_BARS,
    EthSemanticHistoryError,
    _eth_semantic_missing_sessions,
    _eth_semantic_percentiles,
    _eth_semantic_rows_from_hourly,
    required_semantic_hourly_bars,
)

CACHE_END = pd.Timestamp("2026-08-07", tz="UTC")
SESSION_DAYS = 3.0


def semantic_cache(*, sessions: int = 200, end: pd.Timestamp = CACHE_END) -> pd.DataFrame:
    starts = pd.date_range(end=end, periods=sessions, freq="3D", tz="UTC")
    return pd.DataFrame(
        {
            "start": starts,
            "n_cross": [0.4 + 0.001 * i for i in range(sessions)],
            "ch_slope": [0.5 - 0.001 * i for i in range(sessions)],
        }
    )


def hourly_frame(*, hours: int, end: pd.Timestamp) -> pd.DataFrame:
    """A frame whose values depend only on the *timestamp*, not on the window.

    That is what makes the windowed-vs-deep comparison meaningful: two frames
    with different starts must agree on the rows they share.
    """
    index = pd.date_range(end=end, periods=hours, freq="h", tz="UTC")
    age = [int((end - ts) / pd.Timedelta(hours=1)) for ts in index]
    close = [3000.0 + 12.0 * ((a % 11) - 5) + 0.5 * ((a * 7) % 13) for a in age]
    return pd.DataFrame(
        {
            "ts_utc": index - pd.Timedelta(hours=1),
            "close_time": index,
            "open": close,
            "high": [value + 15.0 + 0.2 * (a % 17) for value, a in zip(close, age)],
            "low": [value - 15.0 - 0.2 * (a % 19) for value, a in zip(close, age)],
            "close": close,
        }
    )


class TestRequiredDepth:
    def test_a_current_cache_needs_no_deep_fetch(self):
        cache = semantic_cache()
        before = CACHE_END + timedelta(days=1)
        assert required_semantic_hourly_bars(cache, before) == 0

    @pytest.mark.parametrize("days", [90, 180, 365])
    def test_the_requirement_grows_past_one_capped_fetch(self, days):
        """The audit's acceptance: 90/180/365 days past the cache tail."""
        cache = semantic_cache()
        before = CACHE_END + timedelta(days=days)
        needed = required_semantic_hourly_bars(cache, before)
        assert needed > ETH_SEMANTIC_HOURLY_BARS, (
            f"{days} days behind needs {needed} bars; one capped fetch returns "
            f"{ETH_SEMANTIC_HOURLY_BARS}"
        )
        # 24 h per day plus the 96-bar warm-up, with a little slack for the
        # session grid not landing exactly on the boundary.
        assert needed == pytest.approx(days * 24 + ETH_SEMANTIC_MIN_HOURLY_BARS, rel=0.05)

    def test_an_unusable_cache_does_not_invent_a_requirement(self):
        assert required_semantic_hourly_bars(pd.DataFrame(), CACHE_END) == 0


class TestPaginatedFetch:
    def guard(self, *, pages: int, page_size: int = 1500, base: pd.Timestamp | None = None):
        guard = LiveDataGuard.__new__(LiveDataGuard)
        calls: list[int | None] = []
        end = base or pd.Timestamp("2026-11-05", tz="UTC")

        def fetch(symbol, interval, limit=500, *, end_time_ms=None):
            calls.append(end_time_ms)
            index = len(calls) - 1
            if index >= pages:
                return pd.DataFrame()
            stop = end if end_time_ms is None else pd.Timestamp(end_time_ms, unit="ms", tz="UTC")
            frame = hourly_frame(hours=page_size, end=stop)
            return frame

        guard.fetch_klines = fetch
        guard.calls = calls
        return guard

    def test_pagination_reaches_the_requested_depth(self):
        guard = self.guard(pages=4)
        frame = guard.fetch_klines_paginated("ETHUSDT", "1h", needed=5000)
        assert len(frame) >= 5000
        assert len(guard.calls) == 4
        assert guard.calls[1] is not None, "later pages walk backwards with endTime"

    def test_pagination_stops_when_the_venue_runs_out(self):
        guard = self.guard(pages=2)
        frame = guard.fetch_klines_paginated("ETHUSDT", "1h", needed=10000)
        assert len(frame) == 3000, "two full pages and then empty means history is exhausted"
        assert len(guard.calls) == 3

    def test_no_pages_means_an_empty_frame_not_an_exception(self):
        guard = self.guard(pages=0)
        assert guard.fetch_klines_paginated("ETHUSDT", "1h", needed=100).empty

    def test_the_gate_path_still_works_through_the_shared_helper(self):
        guard = self.guard(pages=2)
        frame = guard.daily_klines_for_gate("ETHUSDT", needed=2000)
        assert len(frame) >= 1591


class TestRebuildAtDistance:
    def test_a_ninety_day_old_cache_can_still_be_rebuilt(self):
        cache = semantic_cache()
        before = CACHE_END + timedelta(days=90)
        missing = _eth_semantic_missing_sessions(cache, before)
        assert missing, "the probe must actually have sessions to rebuild"
        needed = required_semantic_hourly_bars(cache, before)
        frame = hourly_frame(hours=needed, end=pd.Timestamp(before))
        rows = _eth_semantic_rows_from_hourly(frame, missing)
        assert len(rows) == len(missing)

    def test_a_short_frame_still_fails_closed(self):
        cache = semantic_cache()
        before = CACHE_END + timedelta(days=90)
        missing = _eth_semantic_missing_sessions(cache, before)
        short = hourly_frame(hours=ETH_SEMANTIC_HOURLY_BARS, end=pd.Timestamp(before))
        with pytest.raises(EthSemanticHistoryError):
            _eth_semantic_rows_from_hourly(short, missing)

    def test_keeping_only_the_window_the_rank_needs_keeps_the_semantics(self):
        """The audit's requirement: a bounded window must not change the ranking."""
        cache = semantic_cache()
        before = CACHE_END + timedelta(days=45)
        missing = _eth_semantic_missing_sessions(cache, before)
        needed = required_semantic_hourly_bars(cache, before)
        end = pd.Timestamp(before)
        windowed = hourly_frame(hours=needed, end=end)
        full = hourly_frame(hours=needed + 2000, end=end)

        from_window = _eth_semantic_rows_from_hourly(windowed, missing)
        from_full = _eth_semantic_rows_from_hourly(full, missing)

        pd.testing.assert_frame_equal(from_window, from_full)

    def test_the_percentiles_are_reachable_where_they_used_to_fail(self):
        cache = semantic_cache()
        before = CACHE_END + timedelta(days=90)
        needed = required_semantic_hourly_bars(cache, before)
        frame = hourly_frame(hours=needed, end=pd.Timestamp(before))
        raw = {"n_cross": 0.5, "ch_slope": 0.5}
        n_cross_q, ch_slope_q = _eth_semantic_percentiles(
            cache, raw, before, hist_h=frame
        )
        assert 0.0 <= n_cross_q <= 1.0
        assert 0.0 <= ch_slope_q <= 1.0

    def test_the_status_line_reports_the_requirement(self):
        cache = semantic_cache()
        status = signals.eth_semantic_history_status(
            cache, CACHE_END + timedelta(days=120)
        )
        assert status["sessions_behind"] >= 39
        assert status["hourly_bars_required"] > ETH_SEMANTIC_HOURLY_BARS


class TestSnapshotWiring:
    def test_the_live_event_snapshot_uses_the_requested_depth(self):
        """The tick path is `minimal_snapshot_for_event`, not `snapshot`."""
        guard = LiveDataGuard.__new__(LiveDataGuard)
        guard.config = {
            "symbols": {
                "ETH": {"binance_symbol": "ETHUSDT", "sodex_symbol": "ETH-USDT"}
            }
        }
        guard.freshness = {}
        guard.stale = []
        guard.missing = []
        requested: list[int] = []

        def fetch_paginated(symbol, interval, *, needed, **kwargs):
            requested.append(needed)
            return pd.DataFrame({"ts_utc": [pd.Timestamp("2026-11-01", tz="UTC")]})

        guard.fetch_klines_paginated = fetch_paginated
        guard.fetch_klines = lambda *args, **kwargs: pd.DataFrame(
            {"ts_utc": [pd.Timestamp("2026-11-01", tz="UTC")]}
        )
        guard.fetch_funding = lambda *args, **kwargs: pd.Series(dtype=float)
        guard.fetch_dvol = lambda *args, **kwargs: pd.Series(dtype=float)

        guard.minimal_snapshot_for_event("grid", "ETH", semantic_hourly_bars=4400)
        assert requested == [4400]

        requested.clear()
        guard.minimal_snapshot_for_event("grid", "ETH")
        assert requested == [ETH_SEMANTIC_HOURLY_BARS], (
            "without a computed requirement the shallow default stays in place"
        )
