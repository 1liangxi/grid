"""The ETH slow-volatility gate, computed where the data already is.

E11's gate reads a precomputed `date -> flag` CSV because the signal path only ever received hourly bars,
so the expanding percentile could not be computed in-process. That is no longer true: `LiveDataGuard.fetch_klines`
caps `limit` at 1500 for every interval, and **1500 daily bars is 4.1 years** -- enough for the trailing-window
form of the same rule, which E36 measured against the expanding form and found equivalent where it matters:

  * 95.34 % day-by-day agreement between the expanding and trailing flags,
  * **zero** days where the expanding form fires and the trailing one does not,
  * **zero** ETH grid legs in either target window where the two disagree (13 of 35 gated in 2020-2022 by
    both, 0 of 34 in 2023-2026 by both).

So the production form needs no CSV, no refresh step and no file that can go stale: the flag is computed
from the same daily candles the rest of the system already reads, on the decision that needs it.

Causality is exactly E11's: `vol90` is the 90-day rolling standard deviation of daily returns, the
percentile is the share of the trailing window strictly below the most recent observation, and the flag is
read one day back -- so the decision on day D uses information available at D-1's close.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


DEFAULT_TRAILING = 1500
DEFAULT_MIN_OBS = 120
DEFAULT_VOL_WINDOW = 90
DEFAULT_QUANTILE = 2.0 / 3.0


def required_daily_bars(
    trailing: int = DEFAULT_TRAILING, vol_window: int = DEFAULT_VOL_WINDOW
) -> int:
    """Daily closes a caller must supply to get `trailing` volatility observations.

    A trailing window of `trailing` VOLATILITY values needs `trailing + vol_window + 1` prices: the first
    `vol_window` returns have no volatility yet, and the percentile compares the last observation against the
    preceding `trailing - 1`. Fetching `trailing` prices -- what a single `fetch_klines(..., "1d", 1500)`
    returns -- leaves the window short by `vol_window` and silently changes the percentile. Measured on the
    real ETH series: 1,408 observations against 1,499, and **4 of 927 checkpoints took a different gate
    decision** (the review's synthetic series reported 105 of 801; same defect, different magnitude).
    """
    return int(trailing) + int(vol_window) + 1


@dataclass(frozen=True)
class SlowVolGateConfig:
    """`symbols.<COIN>.grid.slowvol_gate`; absent means off, so stored arms keep their behaviour."""

    enabled: bool = False
    trailing: int = DEFAULT_TRAILING
    min_obs: int = DEFAULT_MIN_OBS
    vol_window: int = DEFAULT_VOL_WINDOW
    quantile: float = DEFAULT_QUANTILE

    @classmethod
    def from_grid_config(cls, grid_cfg: dict[str, Any] | None) -> "SlowVolGateConfig":
        raw = (grid_cfg or {}).get("slowvol_gate") or {}
        if not isinstance(raw, dict):
            raise ValueError(f"slowvol_gate must be an object, got {type(raw).__name__}")
        config = cls(
            enabled=bool(raw.get("enabled", False)),
            trailing=int(raw.get("trailing", DEFAULT_TRAILING)),
            min_obs=int(raw.get("min_obs", DEFAULT_MIN_OBS)),
            vol_window=int(raw.get("vol_window", DEFAULT_VOL_WINDOW)),
            quantile=float(raw.get("quantile", DEFAULT_QUANTILE)),
        )
        if config.cfg_errors():
            raise ValueError("; ".join(config.cfg_errors()))
        return config

    def cfg_errors(self) -> list[str]:
        problems = []
        if self.trailing < 2:
            problems.append(f"trailing must be >= 2, got {self.trailing}")
        if self.min_obs < 2:
            problems.append(f"min_obs must be >= 2, got {self.min_obs}")
        if self.vol_window < 2:
            problems.append(f"vol_window must be >= 2, got {self.vol_window}")
        if not (0.0 < self.quantile < 1.0):
            problems.append(f"quantile must be in (0, 1), got {self.quantile}")
        if self.min_obs > self.trailing:
            problems.append(f"min_obs {self.min_obs} exceeds trailing {self.trailing}")
        return problems


@dataclass(frozen=True)
class SlowVolGateReading:
    """One decision's gate state, with enough context to explain it in a log line."""

    available: bool
    gated: bool | None
    as_of: str | None
    vol90: float | None
    percentile: float | None
    observations: int
    reason: str | None


def daily_closes(frame: Any) -> pd.Series:
    """Close series indexed by UTC day, from a 1d kline frame or a DatetimeIndex series."""
    if frame is None or len(frame) == 0:
        return pd.Series(dtype=float)
    series = frame["close"] if isinstance(frame, pd.DataFrame) else frame
    if isinstance(frame, pd.DataFrame):
        if "ts_utc" in frame.columns:
            index = pd.to_datetime(frame["ts_utc"], utc=True)
        elif isinstance(frame.index, pd.DatetimeIndex):
            index = frame.index
        else:
            raise ValueError("daily klines need a ts_utc column or a DatetimeIndex")
    else:
        index = pd.to_datetime(frame.index, utc=True)
    out = pd.Series(np.asarray(series, dtype=float), index=pd.DatetimeIndex(index), name="close")
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


def gate_closes_as_of(frame: Any, before: Any) -> pd.Series:
    """Close series up to the last bar CLOSED at `before`, which is what makes the gate causal.

    A daily bar labelled D closes at D+1 00:00 UTC, so a decision made during day D may use D-1 and must not
    use D: the bar for D is still forming. Binance also returns the in-progress bar as the last element, so
    this drops it in live trading and drops everything after the decision in replay. Without this the gate
    reads the last bar of the whole frame -- measured 2026-09-16: a decision on 2020-11-18 was gated with
    `as_of = 2023-01-01`, i.e. the end of the replay window, and every decision inherited that same value.
    """
    closes = daily_closes(frame)
    if closes.empty or before is None:
        return closes
    cutoff = pd.Timestamp(before)
    cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
    close_times = _close_times(frame, closes)
    return closes[close_times <= cutoff]


def _close_times(frame: Any, closes: pd.Series) -> pd.DatetimeIndex:
    """Each bar's close time: the frame's own column when it has one, else open + 1 day."""
    if isinstance(frame, pd.DataFrame) and "close_time" in frame.columns:
        times = pd.to_datetime(frame["close_time"], utc=True)
        if isinstance(frame, pd.DataFrame) and "ts_utc" in frame.columns:
            keyed = pd.Series(pd.DatetimeIndex(times), index=pd.DatetimeIndex(
                pd.to_datetime(frame["ts_utc"], utc=True)))
            keyed = keyed[~keyed.index.duplicated(keep="last")].sort_index()
            if len(keyed) == len(closes) and keyed.index.equals(closes.index):
                return pd.DatetimeIndex(keyed.to_numpy())
        if len(times) == len(closes):
            return pd.DatetimeIndex(times)
    return pd.DatetimeIndex(closes.index) + pd.Timedelta(days=1)


def slowvol_gate_reading(
    closes: pd.Series,
    *,
    config: SlowVolGateConfig,
) -> SlowVolGateReading:
    """The gate state at the last observation in `closes`, or why it cannot be computed.

    Returns `available=False` with a reason rather than guessing: the caller decides whether an
    unavailable gate means "deploy" or "do not deploy", and the engine treats it as "do not".
    """
    if len(closes) < config.vol_window + config.min_obs:
        return SlowVolGateReading(False, None, None, None, None, len(closes),
                                  "not_enough_daily_history")
    returns = closes.pct_change()
    vol = returns.rolling(config.vol_window).std()
    if vol.empty or not np.isfinite(vol.iloc[-1]):
        return SlowVolGateReading(False, None, None, None, None, len(closes),
                                  "volatility_unavailable")
    window = vol.tail(config.trailing).to_numpy()
    # The comparison is `w[-1] > w[:-1]` averaged over the WHOLE window, NaNs included -- exactly
    # `build_gate.py`'s `rolling.apply`, because that is the rule the stored arms were gated by. Dropping
    # the NaNs instead would divide by a smaller count and read a higher percentile, which gates extra
    # days at the start of the history (measured: 63 extra gated days in 2018-2019, none in either target
    # window).
    prior = window[:-1]
    observations = int(np.isfinite(prior).sum())
    if observations < config.min_obs:
        return SlowVolGateReading(False, None, None, None, None, observations,
                                  "not_enough_observations_in_window")
    percentile = float((prior < window[-1]).mean()) if len(prior) else float("nan")
    if not np.isfinite(percentile):
        return SlowVolGateReading(False, None, None, None, None, observations,
                                  "percentile_unavailable")
    return SlowVolGateReading(
        available=True,
        gated=bool(percentile > config.quantile),
        as_of=closes.index[-1].date().isoformat(),
        vol90=float(vol.iloc[-1]),
        percentile=percentile,
        observations=observations,
        reason=None,
    )
