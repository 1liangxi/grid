"""F09's coverage gate must not confuse "not started" with "stale".

The first version treated a coin whose history has not begun as `missing`, which
deferred every decision in the early window: 66,535 `data_not_ready` events, a
15 MB event log and hours of runtime, with no trend entries at all until SOL
appeared (2021-04) even though BTC and ETH were fully covered. "Has it started?"
and "is it fresh?" are different questions.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import pytest

from live_trading.historical_data import HistoricalDataProvider


def provider(*, coverage: dict[str, str | None], at: str) -> HistoricalDataProvider:
    """`coverage` maps a coin to `"fresh"`, `"ended"` or `None` (never listed),
    with the frames anchored on the decision moment `at`."""
    hist = HistoricalDataProvider.__new__(HistoricalDataProvider)
    moment = pd.Timestamp(at, tz="UTC")

    def last_for(state: str | None) -> pd.Timestamp | None:
        if state is None:
            return None
        if state == "fresh":
            return moment
        if state == "ended":
            return moment - pd.Timedelta(days=30)
        raise ValueError(state)

    def frame(last: pd.Timestamp | None, periods: int, freq: str):
        if last is None:
            return pd.DataFrame()
        index = pd.date_range(end=last, periods=periods, freq=freq)
        return pd.DataFrame(
            {
                "close_time": index,
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 1.0,
            }
        )

    def minute_frame(last: pd.Timestamp | None):
        if last is None:
            return pd.DataFrame()
        return frame(last, 5000, "min").set_index("close_time", drop=False)

    hist.klines = {
        coin: {
            "1h": frame(last_for(state), 500, "h"),
            "1d": frame(last_for(state), 400, "D"),
        }
        for coin, state in coverage.items()
    }
    hist.funding = {}
    hist.dvol = {}
    hist._risk_arrays = {}
    minutes = {coin: minute_frame(last_for(state)) for coin, state in coverage.items()}

    def arrays(coin):
        df = minutes.get(coin)
        if df is None or df.empty:
            return None
        return {
            "close_time_ns": df["close_time"].to_numpy(dtype="datetime64[ns]").astype("int64"),
            "index": df.index.to_numpy(),
            "open": df["open"].to_numpy(dtype=float),
            "high": df["high"].to_numpy(dtype=float),
            "low": df["low"].to_numpy(dtype=float),
            "close": df["close"].to_numpy(dtype=float),
            "volume": df["volume"].to_numpy(dtype=float),
        }

    hist._minute_arrays = arrays
    hist.end = pd.Timestamp("2026-08-16", tz="UTC").to_pydatetime()
    return hist


def moment(value: str):
    return pd.Timestamp(value, tz="UTC").to_pydatetime()


class TestNotStarted:
    def test_a_coin_not_yet_listed_is_not_missing(self):
        hist = provider(
            coverage={"BTC": "fresh", "ETH": "fresh", "SOL": None}, at="2020-06-01"
        )
        hist.now = moment("2020-06-01")
        snap = hist.minimal_snapshot_for_event("trend", "ALL")
        assert snap["data_status"]["status"] == "OK", (
            "BTC and ETH are covered; SOL simply does not exist yet"
        )
        assert snap["data_status"]["not_started"] == ["SOL"]
        assert "SOL" in snap["data_status"]["note"]
        assert snap["coverage"]["SOL"]["started"] is False

    def test_a_coin_whose_history_ended_is_still_refused(self):
        """The distinction must not weaken the actual F09 refusal."""
        hist = provider(
            coverage={"BTC": "ended", "ETH": "ended", "SOL": None}, at="2020-06-01"
        )
        hist.now = moment("2020-06-01")
        snap = hist.minimal_snapshot_for_event("trend", "ALL")
        assert snap["data_status"]["status"] != "OK", (
            "a month after the frames end the decision must still be refused"
        )
        named = snap["data_status"]["stale"] + snap["data_status"]["missing"]
        assert any("BTC" in entry for entry in named)

    def test_a_grid_decision_only_checks_its_own_coin(self):
        hist = provider(
            coverage={"BTC": "fresh", "ETH": "fresh", "SOL": None}, at="2020-06-01"
        )
        hist.now = moment("2020-06-01")
        snap = hist.minimal_snapshot_for_event("grid", "BTC")
        assert snap["data_status"]["status"] == "OK"
        assert set(snap["coverage"]) == {"BTC"}

    def test_started_is_true_once_any_bar_exists(self):
        hist = provider(coverage={"BTC": "fresh"}, at="2020-06-01")
        # The fixture's hourly frame spans 500 hours back from 2020-06-01.
        assert hist.coverage("BTC", moment("2020-05-20"))["started"] is True
        assert hist.coverage("BTC", moment("2020-04-01"))["started"] is False
