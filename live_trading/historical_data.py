"""Local historical data provider for fast replay."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")

# One Binance fapi kline call returns at most this many bars; the live guard and this provider supply the
# same depth so the slow-volatility gate is computed identically in replay and in live trading.
SLOWVOL_GATE_DAILY_BARS = 1500

SYMBOLS_BY_COIN: dict[str, tuple[str, str]] = {
    "BTC": ("BTCUSDT", "BTC-USD"),
    "ETH": ("ETHUSDT", "ETH-USD"),
    "SOL": ("SOLUSDT", "SOL-USD"),
}
COIN_BY_BINANCE_SYMBOL = {
    binance_symbol: coin
    for coin, (binance_symbol, _sodex_symbol) in SYMBOLS_BY_COIN.items()
}


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


# How old the most recent input may be before a replay refuses to use it. The
# minute bound is generous for a database with gaps (a missing minute is normal)
# and tight enough that a window whose coverage has ended cannot keep trading on
# the last bar it happens to hold (audit finding F09, 2026-09-17); the hourly
# bound matches the live guard's `price_1h` freshness of two hours.
RISK_BAR_MAX_AGE_HOURS = 2.0
RISK_HOURLY_MAX_AGE_HOURS = 3.0


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)


class HistoricalDataProvider:
    def __init__(self, start: datetime, end: datetime, db_path: str | os.PathLike[str] | None = None):
        self.start = start.astimezone(timezone.utc)
        self.end = end.astimezone(timezone.utc)
        self.db_path = os.fspath(db_path) if db_path is not None else DB
        # D20/D5 + MA200 needs a warm-up before the requested report window.
        # Loading it here prevents the replay from silently suppressing the
        # first ~200 days of trend signals.
        self.load_start = self.start - pd.Timedelta(days=240)
        self.klines: dict[str, dict[str, pd.DataFrame]] = {}
        self._risk_arrays: dict[str, dict[str, Any] | None] = {}
        self.funding: dict[str, pd.Series] = {}
        self.dvol: dict[str, pd.Series] = {}
        self.load()

    def load(self) -> None:
        conn = sqlite3.connect(self.db_path)
        for coin, (bsym, _ssym) in SYMBOLS_BY_COIN.items():
            df = pd.read_sql_query(
                """
                SELECT ts_utc, open, high, low, close, volume
                FROM candles
                WHERE market='perp' AND symbol=? AND timeframe='1m'
                  AND ts_utc >= ? AND ts_utc <= ?
                ORDER BY ts_utc
                """,
                conn,
                # Minute bars are needed only inside the requested execution
                # window.  Indicator warm-up comes from the compact 1h table.
                params=(bsym, _ms(self.start - pd.Timedelta(days=1)), _ms(self.end)),
            )
            if df.empty:
                continue
            df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
            df["close_time"] = df["ts_utc"] + pd.Timedelta(minutes=1)
            df = df.set_index("ts_utc").sort_index()

            # This table is the historical equivalent of Binance fapi klines
            # and includes the taker/quote fields required by the live SOL C7
            # model.  Resampling candles alone silently disabled SOL signals.
            h1 = pd.read_sql_query(
                """
                SELECT open_time AS ts_utc, open, high, low, close, volume,
                       close_time, quote_volume, taker_buy_volume,
                       taker_buy_quote_volume
                FROM binance_futures_klines
                WHERE symbol=? AND open_time>=? AND open_time<=?
                ORDER BY open_time
                """,
                conn,
                params=(bsym, _ms(self.load_start), _ms(self.end)),
            )
            h1["ts_utc"] = pd.to_datetime(h1["ts_utc"], unit="ms", utc=True)
            h1["close_time"] = pd.to_datetime(h1["close_time"], unit="ms", utc=True)
            h1 = h1.set_index("ts_utc", drop=False).sort_index()
            d1 = h1.resample("1D").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
            ).dropna()
            d1["ts_utc"] = d1.index
            d1["close_time"] = d1.index + pd.Timedelta(days=1)
            self.klines[coin] = {"1m": df, "1h": h1, "1d": d1}

            fund = pd.read_sql_query(
                """
                SELECT funding_time AS ts_utc, funding_rate
                FROM funding WHERE symbol=? AND funding_time>=? AND funding_time<=?
                ORDER BY funding_time
                """,
                conn,
                params=(bsym, _ms(self.load_start), _ms(self.end)),
            )
            if not fund.empty:
                idx = pd.to_datetime(fund["ts_utc"], unit="ms", utc=True)
                self.funding[coin] = pd.Series(fund["funding_rate"].to_numpy(), index=idx)

        for cur in ("BTC", "ETH"):
            rows = pd.read_sql_query(
                """
                SELECT ts_utc, close FROM dvol
                WHERE currency=? AND ts_utc>=? AND ts_utc<=?
                ORDER BY ts_utc
                """,
                conn,
                params=(cur, _ms(self.load_start), _ms(self.end)),
            )
            if not rows.empty:
                idx = pd.to_datetime(rows["ts_utc"], unit="ms", utc=True)
                self.dvol[cur] = pd.Series(rows["close"].to_numpy(), index=idx)
        conn.close()

    def coin_for_symbol(self, bsym: str) -> str:
        return COIN_BY_BINANCE_SYMBOL[bsym]

    def gate_daily(self, symbol: str) -> pd.DataFrame:
        """The slow-volatility gate's daily frame, exactly as the measured CSV was built.

        `E36-gate-deployable/build_gate.py` reads `candles` for **both** markets ordered so `perp` comes
        first and keeps the first row per day. Perp-only history starts 2019-01-01 and the resampled 1h frame
        starts 2020-01-01, against spot from 2017-08-17 -- and the trailing window is 1500 days, so the
        source decides which days are gated before 2022 (measured: 13 gated decisions on 2020-2022 with this
        source, 5 with the resampled frame). Called only when the gate is enabled.
        """
        connection = sqlite3.connect(
            f"file:{getattr(self, 'db_path', None) or DB}?mode=ro", uri=True)
        try:
            frame = pd.read_sql_query(
                "select ts_utc, open, high, low, close from candles "
                "where (market='perp' or market='spot') and symbol=? and timeframe='1d' "
                "order by market, ts_utc",
                connection, params=(symbol,))
        finally:
            connection.close()
        if frame.empty:
            return frame
        frame["ts_utc"] = pd.to_datetime(frame["ts_utc"], unit="ms", utc=True)
        frame = frame.drop_duplicates(subset="ts_utc", keep="first").sort_values("ts_utc")
        return frame.reset_index(drop=True)

    daily_klines_for_gate = gate_daily

    def minimal_snapshot_for_event(
        self, kind: str, coin: str, **_kwargs: Any
    ) -> dict[str, Any]:
        """The replay's version of the live guard's per-event snapshot.

        `semantic_hourly_bars` (which depth the live ETH semantic rebuild needs,
        audit finding F08) is accepted and ignored: this provider serves the
        local market database, whose hourly history is already complete, so there
        is nothing to paginate.
        """
        snap: dict[str, Any] = {}
        if kind == "grid":
            info = SYMBOLS_BY_COIN[coin]
            if coin == "BTC":
                snap["BTC"] = {
                    "binance_symbol": info[0],
                    "sodex_symbol": info[1],
                    "klines_1h": self.klines["BTC"]["1h"].reset_index(drop=True),
                }
            elif coin == "ETH":
                snap["ETH"] = {
                    "binance_symbol": info[0],
                    "sodex_symbol": info[1],
                    "klines_1h": self.klines["ETH"]["1h"].reset_index(drop=True),
                    # The same field the live guard supplies, so the semantic-rank backfill sees one shape in
                    # both paths. Unused by a backtest: the frozen cache covers every stored window.
                    "klines_1h_semantic": self.klines["ETH"]["1h"].reset_index(drop=True),
                }
            elif coin == "SOL":
                snap["SOL"] = {
                    "binance_symbol": info[0],
                    "sodex_symbol": info[1],
                    "klines_1h": self.klines["SOL"]["1h"].reset_index(drop=True),
                    "funding": self.funding.get("SOL", pd.Series(dtype=float)),
                }
                btc_bsym, btc_ssym = SYMBOLS_BY_COIN["BTC"]
                snap["BTC"] = {
                    "binance_symbol": btc_bsym,
                    "sodex_symbol": btc_ssym,
                    "klines_1h": self.klines["BTC"]["1h"].reset_index(drop=True),
                    "funding": self.funding.get("BTC", pd.Series(dtype=float)),
                }
                snap["dvol"] = {
                    "BTC": self.dvol.get("BTC", pd.Series(dtype=float)),
                    "ETH": self.dvol.get("ETH", pd.Series(dtype=float)),
                }
        elif kind == "trend":
            for sym in ("BTC", "ETH", "SOL"):
                bsym, ssym = SYMBOLS_BY_COIN[sym]
                snap[sym] = {
                    "binance_symbol": bsym,
                    "sodex_symbol": ssym,
                    "klines_1d": self.klines[sym]["1d"].reset_index(drop=True),
                }
        snap["data_status"] = self._event_data_status(kind, coin, snap)
        return snap

    def _event_data_status(
        self, kind: str, coin: str, snap: dict[str, Any]
    ) -> dict[str, Any]:
        """Coverage for this decision, instead of an unconditional `OK`.

        The replay used to answer `OK` for every event regardless of what the
        database actually held, so a window whose coverage ended mid-way kept
        evaluating decisions -- and, because the same stale minute bar was then
        fed to the execution backend, kept filling and funding on it (audit
        finding F09). The moments below are the coin's own last closed bar for
        each interval it needs.
        """
        moment = getattr(self, "now", None)
        if moment is None:
            # No simulated clock: this provider is being used by something that
            # only needs the frames (the shadow tools), so keep the historical
            # answer instead of inventing a verdict.
            snap["coverage"] = {}
            return {
                "status": "OK",
                "stale": [],
                "missing": [],
                "note": "coverage not evaluated: no simulated clock",
            }
        coins = [coin] if kind == "grid" else ["BTC", "ETH", "SOL"]
        stale: list[str] = []
        missing: list[str] = []
        not_started: list[str] = []
        coverage: dict[str, Any] = {}
        for symbol in coins:
            if symbol not in snap and kind == "grid":
                continue
            state = self.coverage(symbol, moment)
            coverage[symbol] = state
            if not state["started"]:
                # The coin's history has not begun yet (SOL is not listed until
                # 2021-04). That is not a data fault and must not block a decision
                # that the pre-F09 code evaluated: the signal layer already
                # answers `insufficient_data` per coin. Treating it as `missing`
                # deferred every decision in the window -- 66,535 events, a 15 MB
                # log and hours of runtime, and no trend entries at all until SOL
                # appeared.
                not_started.append(symbol)
            elif state["minute_age_hours"] is None or state["hourly_age_hours"] is None:
                missing.append(f"{symbol}.coverage")
            elif not state["usable"]:
                stale.append(f"{symbol}({kind})")
        snap["coverage"] = coverage
        if stale or missing:
            status = "missing" if missing else "stale"
        else:
            status = "OK"
        result: dict[str, Any] = {"status": status, "stale": stale, "missing": missing}
        if not_started:
            result["not_started"] = not_started
            result["note"] = "history has not begun for: " + ", ".join(not_started)
        return result

    def fetch_closed_klines(self, bsym: str, interval: str, limit: int = 5000, before: datetime | None = None) -> pd.DataFrame:
        coin = self.coin_for_symbol(bsym)
        df = self.klines.get(coin, {}).get(interval, pd.DataFrame())
        if df.empty:
            return df
        if before is None:
            before = self.end
        cutoff = pd.Timestamp(before)
        # close_time is sorted.  Binary search avoids an O(N) boolean scan on
        # every replay minute (which made long replays effectively O(N^2)).
        end = pd.DatetimeIndex(df["close_time"]).searchsorted(cutoff, side="right")
        out = df.iloc[max(0, end - limit):end]
        return out.reset_index(drop=True)

    def _minute_arrays(self, coin: str):
        """Numpy view of the 1m frame for O(1) risk-bar lookup.

        Built once per coin. ``risk_bar`` runs for every coin on most replay
        minutes, and both ``pd.DatetimeIndex(df["close_time"])`` and the
        label-based ``df.loc[timestamp]`` row extraction are O(frame) pandas
        operations over the whole 1m history — profiling a full canonical
        window put ~50% of total runtime in this one accessor. The arrays are
        read-only views, so the returned values are identical.
        """
        cached = self.__dict__.get("_risk_arrays", {}).get(coin)
        if cached is not None:
            return cached
        df = self.klines.get(coin, {}).get("1m")
        if df is None or df.empty:
            self._risk_arrays = self.__dict__.setdefault("_risk_arrays", {})
            self._risk_arrays[coin] = None
            return None
        bundle = {
            # Integer-nanosecond cutoffs, mirroring the original
            # ``pd.DatetimeIndex(df["close_time"]).searchsorted(cutoff)``
            # semantics exactly. Searching a plain int64 array avoids pandas'
            # per-call tz-aware scalar unboxing, which profiling showed
            # dominating a full canonical replay.
            "close_time_ns": df["close_time"].to_numpy(dtype="datetime64[ns]").astype("int64"),
            "index": df.index.to_numpy(),
            "open": df["open"].to_numpy(dtype=float),
            "high": df["high"].to_numpy(dtype=float),
            "low": df["low"].to_numpy(dtype=float),
            "close": df["close"].to_numpy(dtype=float),
            "volume": df["volume"].to_numpy(dtype=float),
        }
        self._risk_arrays = self.__dict__.setdefault("_risk_arrays", {})
        self._risk_arrays[coin] = bundle
        return bundle

    def risk_bar(
        self,
        coin: str,
        before: datetime,
        *,
        max_age_hours: float | None = RISK_BAR_MAX_AGE_HOURS,
    ) -> dict[str, float] | None:
        """The most recent minute bar at or before `before`, if it is recent enough.

        Without an age bound this returns the last bar the database holds however
        old it is, and the replay hands that same bar to `set_bar` on every
        subsequent simulated minute -- letting a stale bar decide limit fills and
        accrue funding again and again. The database's perp 1m coverage ends
        2026-08-11 (ETH) and 2026-08-13 (SOL) while the stored windows run to
        2026-08-16, so this is not hypothetical (audit finding F09, 2026-09-17).
        `max_age_hours=None` restores the unbounded behaviour explicitly.
        """
        arrays = self._minute_arrays(coin)
        if arrays is None:
            return None
        cutoff_ns = int(pd.Timestamp(before).value)
        end = int(np.searchsorted(arrays["close_time_ns"], cutoff_ns, side="right"))
        if end <= 0:
            return None
        pos = end - 1
        ts_utc = pd.Timestamp(arrays["index"][pos])
        if ts_utc.tzinfo is None:
            ts_utc = ts_utc.tz_localize("UTC")
        if max_age_hours is not None:
            age_hours = (pd.Timestamp(before) - ts_utc) / pd.Timedelta(hours=1)
            if age_hours > float(max_age_hours):
                return None
        return {
            "ts_utc": ts_utc.to_pydatetime(),
            "open": float(arrays["open"][pos]),
            "high": float(arrays["high"][pos]),
            "low": float(arrays["low"][pos]),
            "close": float(arrays["close"][pos]),
            "volume": float(arrays["volume"][pos]),
        }

    def _hourly_close_ns(self, coin: str):
        """Cached `close_time` array for the coin's hourly frame.

        `coverage()` runs on every deferred decision, and a deferred decision is
        retried every minute, so the first version's full-frame
        `pd.to_datetime(...) <= moment` mask ran thousands of times and roughly
        doubled the replay's runtime (measured: window A 25 -> 54+ minutes). A
        sorted array and a binary search make the lookup O(log n).
        """
        cache = self.__dict__.setdefault("_hourly_close_cache", {})
        if coin not in cache:
            hourly = self.klines.get(coin, {}).get("1h", pd.DataFrame())
            if hourly.empty:
                cache[coin] = None
            else:
                close = pd.to_datetime(hourly["close_time"], utc=True)
                cache[coin] = close.to_numpy(dtype="datetime64[ns]").astype("int64")
        return cache[coin]

    def coverage(self, coin: str, before: datetime) -> dict[str, Any]:
        """How fresh this coin's minute and hourly inputs are at `before`."""
        moment = pd.Timestamp(before)
        if moment.tzinfo is None:
            moment = moment.tz_localize("UTC")
        minute = self.risk_bar(coin, before, max_age_hours=None)
        minute_last = pd.Timestamp(minute["ts_utc"]) if minute else None
        if minute_last is not None and minute_last.tzinfo is None:
            minute_last = minute_last.tz_localize("UTC")
        hourly_last = None
        close_ns = self._hourly_close_ns(coin)
        if close_ns is not None and len(close_ns):
            pos = int(np.searchsorted(close_ns, int(moment.value), side="right"))
            if pos > 0:
                hourly_last = pd.Timestamp(close_ns[pos - 1], unit="ns", tz="UTC")
        minute_age = (moment - minute_last) / pd.Timedelta(hours=1) if minute_last is not None else None
        hourly_age = (moment - hourly_last) / pd.Timedelta(hours=1) if hourly_last is not None else None
        # "Has this coin's history begun at all?" is a different question from
        # "is it fresh?", and conflating them made every decision in the early
        # window defer (SOL is not listed until 2021-04). Detected from the
        # frames themselves: any bar at or before the moment means it has begun.
        started = bool(
            (close_ns is not None and len(close_ns) and int(close_ns[0]) <= int(moment.value))
            or (minute_last is not None)
        )
        return {
            "minute_age_hours": None if minute_age is None else round(float(minute_age), 4),
            "hourly_age_hours": None if hourly_age is None else round(float(hourly_age), 4),
            "minute_last": None if minute_last is None else minute_last.isoformat(),
            "hourly_last": None if hourly_last is None else hourly_last.isoformat(),
            "started": started,
            "usable": bool(
                started
                and minute_age is not None
                and minute_age <= RISK_BAR_MAX_AGE_HOURS
                and hourly_age is not None
                and hourly_age <= RISK_HOURLY_MAX_AGE_HOURS
            ),
        }

    def _minute_close_ns(self, coin: str):
        """Cached `close_time` array for the coin's 1m frame (see `risk_bar`)."""
        arrays = self._minute_arrays(coin)
        return None if arrays is None else arrays["close_time_ns"]

    def _frame_bounds(
        self, close_ns, moment: pd.Timestamp
    ) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        """First and last bar at or before `moment`, from a sorted close-time array."""
        if close_ns is None or not len(close_ns):
            return None, None
        pos = int(np.searchsorted(close_ns, int(moment.value), side="right"))
        if pos <= 0:
            return None, None
        return (
            pd.Timestamp(close_ns[0], unit="ns", tz="UTC"),
            pd.Timestamp(close_ns[pos - 1], unit="ns", tz="UTC"),
        )

    def _gap_hours(self, moment: pd.Timestamp, last: pd.Timestamp | None) -> float | None:
        if last is None:
            return None
        return round(float((moment - last) / pd.Timedelta(hours=1)), 4)

    def window_coverage(
        self, coins, start: datetime, end: datetime
    ) -> dict[str, Any]:
        """Whether the loaded input covers the window this run claims to replay.

        `coverage()` answers the data guard's question -- "is this coin fresh at
        this simulated moment?" -- which is asked once per minute about the
        present. An artifact asks a different question: did the input cover the
        whole window? The database's perp 1m history ends 2026-08-11 (ETH) and
        2026-08-13 (SOL) while window B runs to 2026-08-16, so a report that says
        nothing about coverage leaves a reader to assume the last days were
        replayed on real bars (audit finding F09, item 5's "complete data
        coverage").

        Freshness is judged with the guard's own bounds, so "covered" here means
        what it means at a decision. Two situations must not be conflated, for the
        same reason F09's gate had to separate them:

        * a coin that is not listed yet when the window starts is *expected*
          (`BTC`/`ETH` from 2020-01, `SOL` until 2021-04) and is the signal
          layer's existing `insufficient_data` case -- reported as
          `listed_after_window_start`;
        * a frame that stops before the window ends *truncates* the run, and is
          reported as `data_ends_before_window_end` with the gap in hours.
        """
        window_start = pd.Timestamp(start)
        window_end = pd.Timestamp(end)
        if window_start.tzinfo is None:
            window_start = window_start.tz_localize("UTC")
        if window_end.tzinfo is None:
            window_end = window_end.tz_localize("UTC")

        symbols: dict[str, Any] = {}
        listed_after_start: list[str] = []
        ends_before_end: list[str] = []
        for coin in coins:
            minute_first, minute_last = self._frame_bounds(
                self._minute_close_ns(coin), window_end)
            hourly_first, hourly_last = self._frame_bounds(
                self._hourly_close_ns(coin), window_end)
            minute_gap = self._gap_hours(window_end, minute_last)
            hourly_gap = self._gap_hours(window_end, hourly_last)
            listed = bool(
                (minute_first is not None and minute_first <= window_start)
                or (hourly_first is not None and hourly_first <= window_start)
            )
            covered = bool(
                minute_gap is not None
                and minute_gap <= RISK_BAR_MAX_AGE_HOURS
                and hourly_gap is not None
                and hourly_gap <= RISK_HOURLY_MAX_AGE_HOURS
            )
            if not listed:
                listed_after_start.append(coin)
            if not covered:
                ends_before_end.append(coin)
            symbols[coin] = {
                "minute_first": None if minute_first is None else minute_first.isoformat(),
                "minute_last": None if minute_last is None else minute_last.isoformat(),
                "hourly_first": None if hourly_first is None else hourly_first.isoformat(),
                "hourly_last": None if hourly_last is None else hourly_last.isoformat(),
                "minute_gap_hours_at_end": minute_gap,
                "hourly_gap_hours_at_end": hourly_gap,
                "listed_at_window_start": listed,
                "covered_at_window_end": covered,
            }
        return {
            "window": {"start": window_start.isoformat(), "end": window_end.isoformat()},
            "symbols": symbols,
            "listed_after_window_start": listed_after_start,
            "data_ends_before_window_end": ends_before_end,
            "covers_window_end": not ends_before_end,
            "freshness_bounds_hours": {
                "minute": RISK_BAR_MAX_AGE_HOURS,
                "hourly": RISK_HOURLY_MAX_AGE_HOURS,
            },
        }

    def risk_series(self, coin: str, before: datetime, limit: int = 5000) -> pd.DataFrame:
        df = self.klines.get(coin, {}).get("1m")
        if df is None or df.empty:
            return pd.DataFrame()
        cutoff = pd.Timestamp(before)
        end = pd.DatetimeIndex(df["close_time"]).searchsorted(cutoff, side="right")
        return df.iloc[max(0, end - limit):end]
