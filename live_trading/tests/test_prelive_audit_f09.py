"""F09: a replay must not keep trading on the last bar it happens to hold.

The local database's perp 1m coverage ends 2026-08-11 12:50 UTC for ETH and
2026-08-13 03:05 for SOL, while the stored windows run to 2026-08-16, and the
hourly frames reach 2026-08-22. `risk_bar()` had no age bound and
`minimal_snapshot_for_event()` answered `OK` unconditionally, so for the tail of
such a window the same stale minute bar was fed to `set_bar` on every simulated
minute -- deciding limit fills and accruing funding over and over -- and
decisions were still evaluated against data that had ended. The audit's O probe:
a query at 2026-08-16 returned a minute bar 107.17 hours old.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest

from live_trading.historical_data import (
    RISK_BAR_MAX_AGE_HOURS,
    RISK_HOURLY_MAX_AGE_HOURS,
    HistoricalDataProvider,
)


def minute_frame(*, last: str, minutes: int = 120) -> pd.DataFrame:
    index = pd.date_range(end=pd.Timestamp(last, tz="UTC"), periods=minutes, freq="min")
    frame = pd.DataFrame(
        {
            "close_time": index,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 1.0,
        }
    )
    # The real provider's minute frames are indexed by close_time *and* keep the
    # column: risk_bar reads the bar's timestamp from the index and the age bound
    # from the column.
    return frame.set_index("close_time", drop=False)


def hourly_frame(*, last: str, hours: int = 500) -> pd.DataFrame:
    index = pd.date_range(end=pd.Timestamp(last, tz="UTC"), periods=hours, freq="h")
    return pd.DataFrame(
        {
            "ts_utc": index - pd.Timedelta(hours=1),
            "close_time": index,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 1.0,
        }
    )


def provider(*, minute_last: str, hourly_last: str) -> HistoricalDataProvider:
    hist = HistoricalDataProvider.__new__(HistoricalDataProvider)
    frame = minute_frame(last=minute_last)
    hist.klines = {
        coin: {"1h": hourly_frame(last=hourly_last)} for coin in ("BTC", "ETH", "SOL")
    }
    hist.funding = {}
    hist.dvol = {}
    hist._risk_arrays = {}
    from live_trading.historical_data import ROOT  # noqa: F401  (import kept explicit)

    hist._minute_frames = {
        coin: frame for coin in ("BTC", "ETH", "SOL")
    }
    hist.minute_frames = hist._minute_frames
    hist.end = pd.Timestamp(hourly_last, tz="UTC").to_pydatetime()

    def _arrays(coin):
        df = hist._minute_frames[coin]
        # Mirrors the real bundle: the timestamp lives in `index`, and there is
        # no separate `close_time` key for risk_bar to read.
        return {
            "close_time_ns": df["close_time"].to_numpy(dtype="datetime64[ns]").astype("int64"),
            "index": df.index.to_numpy(),
            "open": df["open"].to_numpy(dtype=float),
            "high": df["high"].to_numpy(dtype=float),
            "low": df["low"].to_numpy(dtype=float),
            "close": df["close"].to_numpy(dtype=float),
            "volume": df["volume"].to_numpy(dtype=float),
        }

    hist._minute_arrays = _arrays
    return hist


def moment(value: str) -> datetime:
    return pd.Timestamp(value, tz="UTC").to_pydatetime()


class TestRiskBarAge:
    def test_a_fresh_bar_is_returned(self):
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-22 00:00")
        bar = hist.risk_bar("ETH", moment("2026-08-11 12:55"))
        assert bar is not None
        assert bar["close"] == pytest.approx(100.5)

    def test_a_bar_older_than_the_bound_is_refused(self):
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-22 00:00")
        assert hist.risk_bar("ETH", moment("2026-08-16 00:00")) is None

    def test_the_audit_probe_is_exactly_the_refused_case(self):
        """107.17 hours of age at a decision the database cannot cover."""
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-22 00:00")
        decision = moment("2026-08-16 00:00")
        unbounded = hist.risk_bar("ETH", decision, max_age_hours=None)
        age = (decision - pd.Timestamp(unbounded["ts_utc"]).replace(tzinfo=timezone.utc))
        assert age.total_seconds() / 3600 == pytest.approx(107.17, abs=0.05)
        assert hist.risk_bar("ETH", decision) is None
        assert RISK_BAR_MAX_AGE_HOURS < 107.17

    def test_a_gap_of_a_few_minutes_is_not_treated_as_missing_coverage(self):
        """A database with ordinary gaps must keep working."""
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-11 13:00")
        assert hist.risk_bar("ETH", moment("2026-08-11 13:00")) is not None


class TestEventCoverage:
    def test_coverage_reports_the_age_of_both_intervals(self):
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-22 00:00")
        state = hist.coverage("ETH", moment("2026-08-16 00:00"))
        # The hourly frame still reaches the decision (it runs to 08-22); the
        # minute frame does not, which is exactly the asymmetry the audit found.
        assert state["minute_age_hours"] == pytest.approx(107.17, abs=0.05)
        assert state["hourly_age_hours"] == pytest.approx(0.0, abs=0.1)
        assert state["usable"] is False, "the minute gap alone makes it unusable"

    def test_an_event_beyond_minute_coverage_is_not_ok(self):
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-22 00:00")
        hist.now = moment("2026-08-16 00:00")
        snap = hist.minimal_snapshot_for_event("grid", "ETH")
        assert snap["data_status"]["status"] != "OK"
        assert snap["data_status"]["stale"], "the reason must name the coin"
        assert snap["coverage"]["ETH"]["minute_age_hours"] > RISK_BAR_MAX_AGE_HOURS

    def test_a_covered_event_is_still_ok(self):
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-11 13:00")
        hist.now = moment("2026-08-11 12:55")
        snap = hist.minimal_snapshot_for_event("grid", "ETH")
        assert snap["data_status"]["status"] == "OK"

    def test_without_a_simulated_clock_the_historical_answer_is_kept(self):
        """The shadow tools use this provider without a replay clock."""
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-22 00:00")
        snap = hist.minimal_snapshot_for_event("grid", "ETH")
        assert snap["data_status"]["status"] == "OK"
        assert "no simulated clock" in snap["data_status"]["note"]

    def test_the_hourly_bound_can_bind_on_its_own(self):
        """A fresh minute bar over a stale hourly frame is still unusable."""
        hist = provider(minute_last="2026-08-11 16:00", hourly_last="2026-08-11 12:00")
        state = hist.coverage("ETH", moment("2026-08-11 16:00"))
        assert state["minute_age_hours"] <= RISK_BAR_MAX_AGE_HOURS
        assert state["hourly_age_hours"] > RISK_HOURLY_MAX_AGE_HOURS
        assert state["usable"] is False


    def test_the_hourly_lookup_is_cached_because_deferred_decisions_retry(self):
        """A deferred decision is retried every minute; the lookup must be O(log n).

        The first version rebuilt `pd.to_datetime(hourly["close_time"])` on every
        call and roughly doubled the replay's runtime (window A: 25 -> 54+
        minutes, measured).
        """
        hist = provider(minute_last="2026-08-11 12:50", hourly_last="2026-08-22 00:00")
        first = hist._hourly_close_ns("ETH")
        assert first is not None and len(first) > 0
        assert hist._hourly_close_ns("ETH") is first, "the array is built once"
        # Same answers as a full-frame scan, at both ends of the frame.
        early = hist.coverage("ETH", moment("2026-08-11 13:00"))
        late = hist.coverage("ETH", moment("2026-08-21 23:00"))
        assert early["hourly_last"] is not None and late["hourly_last"] is not None
        assert early["hourly_last"] < late["hourly_last"]


class TestReplayFeed:
    def test_the_replay_loop_records_skipped_bars(self):
        source = open("live_trading/replay_engine.py", encoding="utf-8").read()
        assert "stale_bar_skips" in source
        assert '"stale_bar_skips"' in source, "the report must carry the counter"
        assert "hist.now = replay_now" in source, "coverage needs the simulated clock"
