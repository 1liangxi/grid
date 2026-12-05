"""The report must say whether its input covered the window it replayed.

F09 found the replay reusing a minute bar that had stopped arriving, and the
audit's §9 item 5 asks for complete data coverage as part of a trustworthy
backtest identity. A report that is silent about coverage leaves its reader to
assume the whole window ran on real bars: this database's perp 1m history ends
2026-08-11 (ETH) and 2026-08-13 (SOL) while window B runs to 2026-08-16.

The two situations must stay distinguishable, for the same reason F09's gate had
to separate them: a coin that is not listed yet when the window starts is
expected (SOL until 2021-04) and is the signal layer's `insufficient_data` case,
while a frame that stops before the window ends truncates the run.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from live_trading.historical_data import (
    RISK_BAR_MAX_AGE_HOURS,
    RISK_HOURLY_MAX_AGE_HOURS,
    HistoricalDataProvider,
)

END = pd.Timestamp("2026-08-16 00:00", tz="UTC")


def _frame(last: pd.Timestamp | None, freq: str, periods: int) -> pd.DataFrame:
    if last is None:
        return pd.DataFrame()
    index = pd.date_range(end=last, periods=periods, freq=freq)
    frame = pd.DataFrame(
        {
            "close_time": index,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1.0,
        }
    )
    return frame.set_index("close_time", drop=False)


def provider(spec: dict[str, dict[str, object]]) -> HistoricalDataProvider:
    """A provider whose frames end where `spec` says they end.

    `spec[coin]` may set `minute`, `hourly` (last bar, or `None` for no data) and
    `minute_periods`/`hourly_periods` (how far back the frame reaches).
    """
    hist = HistoricalDataProvider.__new__(HistoricalDataProvider)
    hist.klines = {}
    for coin, ends in spec.items():
        hist.klines[coin] = {
            "1m": _frame(ends.get("minute"), "min", int(ends.get("minute_periods", 5000))),
            "1h": _frame(ends.get("hourly"), "h", int(ends.get("hourly_periods", 5000))),
        }
    hist.funding = {}
    hist.dvol = {}
    hist._risk_arrays = {}
    return hist


def window_start(value: str) -> pd.Timestamp:
    return pd.Timestamp(value, tz="UTC")


class TestWindowCoverage:
    def test_a_covered_window_reports_no_gaps(self):
        hist = provider(
            {
                "BTC": {"minute": END, "hourly": END, "minute_periods": 5000},
                "ETH": {"minute": END, "hourly": END, "minute_periods": 5000},
            }
        )
        coverage = hist.window_coverage(["BTC", "ETH"], window_start("2026-08-14"), END)
        assert coverage["covers_window_end"] is True
        assert coverage["data_ends_before_window_end"] == []
        assert coverage["listed_after_window_start"] == []
        assert coverage["symbols"]["BTC"]["listed_at_window_start"] is True
        assert coverage["symbols"]["BTC"]["minute_gap_hours_at_end"] == 0.0
        assert coverage["window"]["end"] == END.isoformat()

    def test_data_ending_before_the_window_is_reported_with_the_gap(self):
        """The audit's O probe: a 107.17-hour-old minute bar inside the window."""
        last = END - pd.Timedelta(hours=107.1667)
        hist = provider(
            {
                "BTC": {"minute": END, "hourly": END},
                "ETH": {"minute": last, "hourly": last},
            }
        )
        coverage = hist.window_coverage(["BTC", "ETH"], window_start("2026-08-01"), END)
        assert coverage["covers_window_end"] is False
        assert coverage["data_ends_before_window_end"] == ["ETH"]
        assert coverage["symbols"]["ETH"]["minute_gap_hours_at_end"] == 107.1667
        assert coverage["symbols"]["ETH"]["covered_at_window_end"] is False
        assert coverage["symbols"]["BTC"]["covered_at_window_end"] is True

    def test_a_coin_listed_after_the_window_start_is_not_a_truncation(self):
        """SOL does not exist for the first 15 months of window A; that is not a
        data defect, and reporting it as one would make window A look broken."""
        hist = provider(
            {
                "ETH": {"minute": END, "hourly": END, "minute_periods": 5000},
                # SOL's frames begin two days after the window does.
                "SOL": {
                    "minute": END,
                    "hourly": END,
                    "minute_periods": 400,
                    "hourly_periods": 40,
                },
            }
        )
        coverage = hist.window_coverage(["ETH", "SOL"], window_start("2026-08-14"), END)
        assert coverage["listed_after_window_start"] == ["SOL"]
        assert coverage["symbols"]["SOL"]["listed_at_window_start"] is False
        assert coverage["data_ends_before_window_end"] == []
        assert coverage["covers_window_end"] is True

    def test_a_coin_with_no_data_at_all_is_reported_as_uncovered(self):
        hist = provider({"BTC": {"minute": None, "hourly": None}})
        coverage = hist.window_coverage(["BTC"], window_start("2026-08-01"), END)
        assert coverage["data_ends_before_window_end"] == ["BTC"]
        assert coverage["symbols"]["BTC"]["minute_last"] is None
        assert coverage["symbols"]["BTC"]["minute_gap_hours_at_end"] is None

    def test_coverage_uses_the_data_guards_own_freshness_bounds(self):
        """Otherwise "covered" in the artifact and "usable" at a decision would
        be two different claims about the same bars."""
        minute_ok = END - pd.Timedelta(hours=RISK_BAR_MAX_AGE_HOURS - 0.5)
        hourly_stale = END - pd.Timedelta(hours=RISK_HOURLY_MAX_AGE_HOURS + 1.0)
        hist = provider(
            {
                "BTC": {
                    "minute": minute_ok,
                    "hourly": hourly_stale,
                    "minute_periods": 5000,
                    "hourly_periods": 20000,
                }
            }
        )
        coverage = hist.window_coverage(["BTC"], window_start("2026-08-10"), END)
        assert coverage["symbols"]["BTC"]["covered_at_window_end"] is False
        assert coverage["freshness_bounds_hours"] == {
            "minute": RISK_BAR_MAX_AGE_HOURS,
            "hourly": RISK_HOURLY_MAX_AGE_HOURS,
        }
        # ... and the minute side alone would have passed.
        assert coverage["symbols"]["BTC"]["minute_gap_hours_at_end"] <= (
            RISK_BAR_MAX_AGE_HOURS
        )


class TestReportCarriesIt:
    def test_the_replay_report_includes_the_coverage_block(self):
        source = Path("live_trading/replay_engine.py").read_text(encoding="utf-8")
        assert '"data_coverage"' in source, (
            "a missing field is indistinguishable from a field nobody added"
        )
        assert "window_coverage" in source
