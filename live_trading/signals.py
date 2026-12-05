"""Live signal engine for the frozen BTC/ETH/SOL grid strategy."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
from backtest_range_features import load_1h, range_semantic_features  # noqa: E402

from .sol_model import sol_signal  # noqa: E402
from .slowvol_gate import (  # noqa: E402
    SlowVolGateConfig,
    SlowVolGateReading,
    gate_closes_as_of,
    slowvol_gate_reading,
)


CN_UTC_OFFSET = 8
ETH_SEMANTIC_WINDOW = 52
ETH_SEMANTIC_MIN_PERIODS = 20
ETH_MAX_GRID_RANGE = 0.06


def _utc_timestamp(value: Any | None) -> pd.Timestamp:
    ts = pd.Timestamp.now(tz="UTC") if value is None else pd.Timestamp(value)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def _as_utc(df: pd.DataFrame, before: Any | None = None) -> pd.DataFrame:
    if "ts_utc" in df.columns and not isinstance(df.index, pd.DatetimeIndex):
        out = df.copy()
        if "close_time" in out.columns and before is not None:
            out = out[out["close_time"] <= pd.Timestamp(before)]
        out.index = pd.to_datetime(out["ts_utc"], utc=True)
        return out
    if isinstance(df.index, pd.DatetimeIndex):
        if "close_time" in df.columns and before is not None:
            return df[df["close_time"] <= pd.Timestamp(before)]
        return df
    raise ValueError("klines must have ts_utc column or DatetimeIndex")


def _daily_from_hourly(h1: pd.DataFrame, before: Any | None = None) -> pd.DataFrame:
    h = _as_utc(h1, before)
    return h.resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()


def _efficiency_ratio(closes: list[float]) -> float:
    if len(closes) < 2:
        return np.nan
    diffs = [abs(closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    path = sum(diffs)
    return float(abs(closes[-1] - closes[0]) / path) if path > 0 else 0.0


def _prior_cn_week_er(h1: pd.DataFrame, before: Any | None = None) -> float:
    h = _as_utc(h1, before)
    closes_by_day: dict[Any, list[float]] = {}
    for ts, row in h.iterrows():
        dt = ts.tz_convert("Asia/Shanghai")
        closes_by_day.setdefault(dt.date(), []).append(float(row["close"]))
    days = sorted(closes_by_day)
    if len(days) < 9:
        return np.nan
    last_day = days[-1]
    monday = last_day - timedelta(days=last_day.weekday())
    prior = [d for d in days if monday <= d <= last_day]
    if len(prior) < 5:
        return np.nan
    closes = [closes_by_day[d][-1] for d in prior]
    prev_idx = days.index(prior[0]) - 1
    if prev_idx < 0:
        return np.nan
    prev_close = closes_by_day[days[prev_idx]][-1]
    return _efficiency_ratio([prev_close] + closes)


def btc_signal(snap: dict[str, Any]) -> dict[str, Any]:
    before = snap.get("decision_time")
    h1 = _as_utc(snap["BTC"]["klines_1h"], before)
    if len(h1) < 73:
        return {"deploy": False, "reason": "insufficient_data"}
    closes = h1["close"].astype(float)
    highs = h1["high"].astype(float)
    lows = h1["low"].astype(float)
    last = float(closes.iloc[-1])
    rng72 = (highs.iloc[-72:].max() - lows.iloc[-72:].min()) / last if last else np.nan
    pw_er = _prior_cn_week_er(h1, before)
    if not np.isfinite(rng72) or not np.isfinite(pw_er):
        return {"deploy": False, "reason": "missing_indicator"}
    deploy = bool(0.03 <= rng72 <= 0.06 and pw_er < 0.45)
    width = float(np.clip(rng72, 0.02, 0.06))
    return {
        "deploy": deploy,
        "rng72": round(float(rng72), 4),
        "pw_er": round(float(pw_er), 4),
        "width": width,
        "research_half_width_pct": width,
    }


def _current_eth_range_features(h1: pd.DataFrame, n_hours: int = 72, before: Any | None = None) -> dict[str, float]:
    h = _as_utc(h1, before).copy()
    h = h.sort_index()
    HH = h["high"].rolling(n_hours).max()
    LL = h["low"].rolling(n_hours).min()
    close = h["close"].astype(float)
    mid = (HH + LL) / 2
    hh_drift = HH.diff(24) / close
    ll_drift = LL.diff(24) / close
    ch_slope = (hh_drift + ll_drift) / 2
    above = (close > mid).astype(int)
    n_cross = above.diff().abs().rolling(n_hours).sum()
    return {
        "n_cross": float(n_cross.iloc[-1]) if pd.notna(n_cross.iloc[-1]) else np.nan,
        "ch_slope": float(ch_slope.iloc[-1]) if pd.notna(ch_slope.iloc[-1]) else np.nan,
    }


@lru_cache(maxsize=8)
def _read_eth_semantic_history_csv(path: str, mtime_ns: int, size: int) -> pd.DataFrame:
    """Read one immutable-on-disk semantic snapshot keyed by its file identity."""
    del mtime_ns, size  # cache-key inputs; content is read only on a cache miss
    sem = pd.read_csv(path).reset_index(drop=True)
    if "start" in sem.columns:
        sem["start"] = pd.to_datetime(sem["start"], utc=True)
        sem = sem.sort_values("start").reset_index(drop=True)
    return sem


def _load_eth_semantic_history() -> pd.DataFrame:
    """Load causal semantic history without re-reading an unchanged modern cache."""
    hist_csv = os.path.join(ROOT, "output", "eth_semantic_history.csv")
    sem: pd.DataFrame | None = None
    try:
        stat = os.stat(hist_csv)
    except OSError:
        stat = None
    if stat is not None:
        sem = _read_eth_semantic_history_csv(
            hist_csv, int(stat.st_mtime_ns), int(stat.st_size)
        ).copy()
        if "start" in sem.columns:
            return sem

    # Legacy caches without a timestamp still require the canonical sorted
    # session dataset so row-for-row alignment can be verified exactly as before.
    base = load_cached("ETHUSDT").sort_values("start").reset_index(drop=True)
    if sem is None and os.path.exists(hist_csv):
        sem = pd.read_csv(hist_csv).reset_index(drop=True)
    if sem is not None:
        if "start" not in sem.columns and len(sem) == len(base):
            sem.insert(0, "start", base["start"].to_numpy())
        if "start" in sem.columns:
            sem["start"] = pd.to_datetime(sem["start"], utc=True)
            return sem.sort_values("start").reset_index(drop=True)
    hist_h = load_1h("ETHUSDT")
    feats = range_semantic_features(base, hist_h)
    sem = pd.concat(
        [base[["start"]].reset_index(drop=True), feats.reset_index(drop=True)],
        axis=1,
    )
    sem["start"] = pd.to_datetime(sem["start"], utc=True)
    return sem.sort_values("start").reset_index(drop=True)


def _lagged_rolling_percentile(
    history: pd.Series,
    *,
    window: int = ETH_SEMANTIC_WINDOW,
    min_periods: int = ETH_SEMANTIC_MIN_PERIODS,
) -> float:
    """Return the lagged rolling rank at the next session position."""
    series = pd.to_numeric(history, errors="coerce").reset_index(drop=True)
    # The sentinel keeps the current session out of the sample while making
    # this exactly equivalent to rolling(...).rank(...).shift(1) at the next
    # session position. The rolling window remains row-based, including NaNs.
    series = pd.concat([series, pd.Series([np.nan])], ignore_index=True)
    rank = series.rolling(window, min_periods=min_periods).rank(pct=True).shift(1)
    value = rank.iloc[-1]
    if pd.isna(value):
        return np.nan
    return float(value)


class EthSemanticHistoryError(RuntimeError):
    """The cached ETH semantic history cannot be brought up to date for this decision."""


# The cached history is a frozen research artifact (`output/eth_semantic_history.csv`). In live trading time
# keeps moving past its last session, and the rank it produces then never changes: measured 2026-09-16, every
# decision after the cache's last session (2026-08-07) returns n_cross_q 0.0673 / ch_slope_q 0.6731, and
# 0.0673 < 0.6 means **the ETH grid is refused forever** while prices keep updating. The rows are therefore
# completed on the fly from the hourly frame, using the cached pipeline's own definition: features measured
# one hour before each session start. Nothing on disk is mutated, so every stored backtest still reads the
# same frozen file.
# The feature function's true lookback, in hours: `rolling(72)` for the channel
# extremes, another `rolling(72)` on the crossing series built from the channel
# midpoint, and `diff(24)` on the extremes. The earliest index any of them needs
# is `i - 142`, so 143 bars is the first depth that reproduces the cached
# pipeline. The first version of this constant said 96 (the channel plus the
# drift) and a 90-day rebuild produced a *different* `n_cross` for the earliest
# session than a deeper frame did -- the silent semantic drift this constant
# exists to prevent (audit finding F08, 2026-09-17).
ETH_SEMANTIC_MIN_HOURLY_BARS = 143


def _eth_semantic_missing_sessions(sem: pd.DataFrame, before: Any | None) -> list[pd.Timestamp]:
    """Session starts between the cache's last row and `before`, on the cache's own session grid."""
    if "start" not in sem.columns or sem.empty:
        raise EthSemanticHistoryError("eth semantic history is empty or has no start column")
    starts = pd.to_datetime(sem["start"], utc=True).sort_values()
    spacing_days = (
        starts.diff().dt.total_seconds().div(86400).median() if len(starts) > 1 else float("nan")
    )
    if not np.isfinite(spacing_days) or not 1.0 <= spacing_days <= 31.0:
        raise EthSemanticHistoryError(
            f"eth semantic history spacing is {spacing_days!r} days; refusing to infer a session grid"
        )
    cutoff = _utc_timestamp(before)
    missing: list[pd.Timestamp] = []
    candidate = starts.iloc[-1]
    while True:
        candidate = candidate + pd.Timedelta(days=float(spacing_days))
        if candidate >= cutoff:
            return missing
        missing.append(candidate)
        if len(missing) > 400:
            raise EthSemanticHistoryError("eth semantic history is more than 400 sessions behind")


def _eth_semantic_rows_from_hourly(
    h1: pd.DataFrame, session_starts: list[pd.Timestamp]
) -> pd.DataFrame:
    """Rebuild the cached feature rows for `session_starts` from the hourly frame.

    Uses `_current_eth_range_features` evaluated one hour before each session start, which is exactly what
    `range_semantic_features` did when the cache was built (`t = s - 1h`, then `asof(t)`).
    """
    frame = _as_utc(h1)
    rows = []
    for start in session_starts:
        measured_at = start - pd.Timedelta(hours=1)
        # Two coverage conditions, because a frame that stops BEFORE the session would otherwise be used to
        # build a row that the cached pipeline computed from data at the session itself -- a silent mismatch
        # rather than a refusal (this is what the first version of the check missed).
        if frame.empty or pd.Timestamp(frame["ts_utc"].max()) < measured_at - pd.Timedelta(hours=1):
            raise EthSemanticHistoryError(
                f"hourly history ends "
                f"{None if frame.empty else pd.Timestamp(frame['ts_utc'].max()).isoformat()} before the "
                f"session measured at {measured_at.isoformat()}"
            )
        if "close_time" in frame.columns:
            usable = frame[frame["close_time"] <= measured_at]
        else:
            usable = frame[frame.index <= measured_at]
        if len(usable) < ETH_SEMANTIC_MIN_HOURLY_BARS:
            raise EthSemanticHistoryError(
                f"hourly history does not reach {measured_at.isoformat()} "
                f"(needs {ETH_SEMANTIC_MIN_HOURLY_BARS} bars, has {len(usable)})"
            )
        features = _current_eth_range_features(frame, before=measured_at)
        if not np.isfinite(features["n_cross"]) or not np.isfinite(features["ch_slope"]):
            raise EthSemanticHistoryError(
                f"eth semantic features unavailable for the session starting {start.isoformat()}"
            )
        rows.append(
            {"start": start, "n_cross": features["n_cross"], "ch_slope": features["ch_slope"]}
        )
    return pd.DataFrame(rows)


def _eth_semantic_percentiles(
    sem: pd.DataFrame,
    raw: dict[str, float],
    before: Any | None,
    *,
    hist_h: pd.DataFrame | None = None,
) -> tuple[float, float]:
    if "start" not in sem.columns:
        raise ValueError("ETH semantic history requires start timestamps")
    cutoff = _utc_timestamp(before)
    starts = pd.to_datetime(sem["start"], utc=True)
    history = sem.loc[starts < cutoff].sort_values("start")
    missing = _eth_semantic_missing_sessions(sem, before)
    if missing:
        if hist_h is None or len(hist_h) == 0:
            raise EthSemanticHistoryError(
                f"eth semantic history ends {starts.max().date()} and {len(missing)} session(s) are missing "
                "before this decision, with no hourly frame to rebuild them from"
            )
        history = pd.concat(
            [history, _eth_semantic_rows_from_hourly(hist_h, missing)], ignore_index=True
        ).sort_values("start")
    n_cross_q = _lagged_rolling_percentile(history["n_cross"])
    ch_slope_q = _lagged_rolling_percentile(history["ch_slope"])
    return n_cross_q, ch_slope_q


def required_semantic_hourly_bars(
    sem: pd.DataFrame | None = None, before: Any | None = None
) -> int:
    """How many hourly bars the semantic rebuild needs, ending at `before`.

    The rebuild evaluates the cache pipeline one hour before each missing session
    start, and each of those evaluations needs `ETH_SEMANTIC_MIN_HOURLY_BARS`
    bars of history behind it. A single capped 1,500-bar fetch (~62 days) covers
    that only while the frozen cache is recent; once it is months behind, the
    earliest missing session has no data and the ETH grid is refused forever
    (audit finding F08, 2026-09-17: the frozen cache ends 2026-08-07 and a
    November decision still could not be evaluated).

    Returns 0 when nothing is missing, so the caller can keep the shallow fetch.
    """
    history = _load_eth_semantic_history() if sem is None else sem
    try:
        missing = _eth_semantic_missing_sessions(history, before)
    except EthSemanticHistoryError:
        return 0
    if not missing:
        return 0
    cutoff = _utc_timestamp(before)
    earliest = pd.Timestamp(missing[0]) - pd.Timedelta(hours=1)
    span_hours = (cutoff - earliest) / pd.Timedelta(hours=1)
    return int(span_hours) + ETH_SEMANTIC_MIN_HOURLY_BARS + 2


def eth_semantic_history_status(
    sem: pd.DataFrame | None = None, before: Any | None = None
) -> dict[str, Any]:
    """How far behind the frozen cache is, for a startup line an operator can see."""
    history = _load_eth_semantic_history() if sem is None else sem
    if "start" not in history.columns or history.empty:
        return {"sessions": 0, "last_session": None, "sessions_behind": None, "note": "unavailable"}
    starts = pd.to_datetime(history["start"], utc=True).sort_values()
    status = {
        "sessions": int(len(starts)),
        "last_session": starts.iloc[-1].date().isoformat(),
        "sessions_behind": None,
        "hourly_bars_required": required_semantic_hourly_bars(history, before),
    }
    try:
        status["sessions_behind"] = len(_eth_semantic_missing_sessions(history, before))
    except EthSemanticHistoryError as exc:
        status["note"] = str(exc)
    return status


def slowvol_gate_config(snap: dict[str, Any]) -> tuple[SlowVolGateConfig, str | None]:
    """The gate's configuration and, if it is unusable, why.

    An ABSENT section means OFF -- the behaviour every stored arm was measured with. A section that is
    present but invalid is a different thing, and the first version of this function collapsed the two into
    "off", so a typo in `quantile` silently ran the grid UNGATED, which is the opposite of the fail-closed
    design (audit finding, 2026-09-16; the test that locked it in has been replaced).
    """
    raw = snap.get("grid_slowvol_gate")
    if raw is None:
        return SlowVolGateConfig(enabled=False), None
    try:
        return SlowVolGateConfig.from_grid_config({"slowvol_gate": raw}), None
    except (TypeError, ValueError) as exc:
        return SlowVolGateConfig(enabled=False), str(exc)


def eth_signal(snap: dict[str, Any]) -> dict[str, Any]:
    before = snap.get("decision_time")
    h1 = _as_utc(snap["ETH"]["klines_1h"], before)
    d1 = _daily_from_hourly(h1, before)
    if len(d1) < 11 or len(h1) < 73:
        return {"deploy": False, "reason": "insufficient_data"}
    raw = _current_eth_range_features(h1, before=before)
    hh10 = d1["high"].rolling(10).max().iloc[-1]
    ll10 = d1["low"].rolling(10).min().iloc[-1]
    close10 = float(d1["close"].iloc[-1])
    pos10 = (close10 - ll10) / (hh10 - ll10) if hh10 > ll10 else np.nan
    if not np.isfinite(raw["n_cross"]) or not np.isfinite(raw["ch_slope"]) or not np.isfinite(pos10):
        return {"deploy": False, "reason": "missing_indicator"}
    try:
        sem = _load_eth_semantic_history()
        rank_history = snap.get("ETH", {}).get("klines_1h_semantic")
        if rank_history is None:
            rank_history = snap["ETH"].get("klines_1h")
        n_cross_q, ch_slope_q = _eth_semantic_percentiles(sem, raw, before, hist_h=rank_history)
    except EthSemanticHistoryError as exc:
        # Fail closed, loudly, with the reason a cache problem is indistinguishable from a strategy signal
        # otherwise: measured 2026-09-16 the frozen cache refuses the ETH grid forever.
        return {"deploy": False, "reason": "eth_semantic_history_stale", "detail": str(exc)}
    except Exception:
        return {"deploy": False, "reason": "eth_historical_rank_unavailable"}
    if not np.isfinite(n_cross_q) or not np.isfinite(ch_slope_q) or not np.isfinite(pos10):
        return {"deploy": False, "reason": "missing_indicator"}
    rng72 = _rng72_from_hourly(h1)
    if not np.isfinite(rng72):
        return {"deploy": False, "reason": "missing_indicator"}
    semantic_deploy = bool(n_cross_q >= 0.6 and ch_slope_q <= 0.4 and pos10 <= 0.90)
    range_compatible = bool(rng72 <= ETH_MAX_GRID_RANGE)
    deploy = semantic_deploy
    # ETH slow-volatility gate, config-driven and computed in-process (see `slowvol_gate.py`). E11 read a
    # precomputed CSV because the signal path only had hourly bars; `fetch_klines` allows 1500 daily bars,
    # which is what the trailing-window form of the same rule needs, and E36 measured the two forms
    # equivalent where it matters (no ETH grid leg differs in either window).
    #
    # Fail closed: with the gate enabled and its daily history unavailable, the grid does NOT deploy.
    # A gate that cannot be evaluated must not silently run ungated -- that is the F5 lesson.
    gate_config, gate_config_error = slowvol_gate_config(snap)
    slowvol_gate: bool | None = None
    gate_detail: dict[str, Any] = {}
    if gate_config_error is not None:
        # Present but unusable: refuse to deploy rather than run ungated (audit finding, 2026-09-16).
        return {
            "deploy": False,
            "reason": "slowvol_gate_config_invalid",
            "slowvol_gate": None,
            "slowvol_gate_note": gate_config_error,
        }
    if gate_config.enabled and deploy:
        daily = snap.get("ETH", {}).get("klines_1d")
        try:
            reading = slowvol_gate_reading(gate_closes_as_of(daily, before), config=gate_config)
        except Exception as exc:  # noqa: BLE001 - a research input must never crash the live path
            reading = SlowVolGateReading(False, None, None, None, None, 0,
                                         f"{type(exc).__name__}: {exc}")
        gate_detail = {
            "slowvol_gate_available": reading.available,
            "slowvol_gate_as_of": reading.as_of,
            "slowvol_gate_vol90": reading.vol90,
            "slowvol_gate_pct": reading.percentile,
            "slowvol_gate_obs": reading.observations,
            "slowvol_gate_note": reading.reason,
        }
        if not reading.available:
            return {
                "deploy": False,
                "reason": "slowvol_gate_unavailable",
                "slowvol_gate": None,
                **gate_detail,
            }
        slowvol_gate = reading.gated
        if reading.gated:
            deploy = False
    result = {
        "deploy": deploy,
        "n_cross": round(raw["n_cross"], 4),
        "ch_slope": round(raw["ch_slope"], 4),
        "n_cross_q": round(n_cross_q, 4),
        "ch_slope_q": round(ch_slope_q, 4),
        "pos10": round(float(pos10), 4),
        "rng72": float(rng72),
        "width": float(np.clip(rng72, 0.02, ETH_MAX_GRID_RANGE)),
        "research_half_width_pct": float(np.clip(rng72, 0.02, ETH_MAX_GRID_RANGE)),
        "range_compatible": range_compatible,
        "slowvol_gate": slowvol_gate,
        **gate_detail,
    }
    return result


def _rng72_from_hourly(h1: pd.DataFrame) -> float:
    h = _as_utc(h1)
    if len(h) < 72:
        return np.nan
    closes = h["close"].astype(float)
    highs = h["high"].astype(float)
    lows = h["low"].astype(float)
    return float((highs.iloc[-72:].max() - lows.iloc[-72:].min()) / closes.iloc[-1])


@dataclass(frozen=True)
class TrendLookbacks:
    """The trend leg's Donchian pair and MA filter, as data rather than as literals in the body.

    `trend_leg.entry_exit.{entry_donchian,exit_donchian,ma_filter,long_only}` sat in
    `live_config.json` while `trend_signals` ignored all four and hardcoded 20 / 5 / 200: a config
    change to them was a silent no-op, measured mechanically (E43-trend-stop/key_audit.py found 0
    config reads for all four keys). These defaults reproduce the hardcoded behaviour byte for byte,
    including the `len(d) < 205` history guard, which becomes `max(entry, exit, ma_filter, 1) + 5`.

    Values are frozen at 20 / 5 / 200 by the E44/E45 result, not by inheritance: those experiments
    showed the trend leg's SELECTION parameters rank differently on the two windows (the MA ordering
    reverses; the Donchian 40/20 pair goes from first to last, -83.99 pp against the target), so
    changing them is a new experiment, not a tuning step. `ma_filter = 0` disables the filter.
    """

    entry: int = 20
    exit: int = 5
    ma_filter: int = 200
    long_only: bool = False

    def __post_init__(self) -> None:
        if int(self.entry) < 1 or int(self.exit) < 1:
            raise ValueError(
                f"Donchian lookbacks must be >= 1: entry={self.entry!r} exit={self.exit!r}"
            )
        if int(self.ma_filter) < 0:
            raise ValueError(
                f"ma_filter must be >= 0, where 0 disables the filter: {self.ma_filter!r}"
            )


DEFAULT_TREND_LOOKBACKS = TrendLookbacks()


def trend_signals(
    snap: dict[str, Any],
    lookbacks: "TrendLookbacks | None" = None,
) -> dict[str, dict[str, Any]]:
    lb = lookbacks or DEFAULT_TREND_LOOKBACKS
    entry_n, exit_n, ma_n = int(lb.entry), int(lb.exit), int(lb.ma_filter)
    need = max(entry_n, exit_n, ma_n, 1) + 5
    out: dict[str, dict[str, Any]] = {}
    before = snap.get("decision_time")
    for coin in ("BTC", "ETH", "SOL"):
        d = _as_utc(snap[coin]["klines_1d"], before).sort_index()
        if len(d) < need:
            out[coin] = {"signal": "hold", "reason": "insufficient_data"}
            continue
        close = d["close"].astype(float)
        high = d["high"].astype(float)
        low = d["low"].astype(float)
        prev = close.shift(1)
        tr = pd.concat(
            [
                high - low,
                (high - prev).abs(),
                (low - prev).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
        hh_entry = high.rolling(entry_n).max().shift(1)
        ll_entry = low.rolling(entry_n).min().shift(1)
        hh_exit = high.rolling(exit_n).max().shift(1)
        ll_exit = low.rolling(exit_n).min().shift(1)
        ma = close.rolling(ma_n).mean().shift(1) if ma_n > 0 else None
        last_close = float(close.iloc[-1])
        if ma is None:
            # ma_filter = 0 disables the direction filter: both directions are allowed.
            above_ma = below_ma = True
        else:
            above_ma = bool(last_close > ma.iloc[-1])
            below_ma = bool(last_close < ma.iloc[-1])
        up = bool(last_close > hh_entry.iloc[-1] and above_ma)
        dn = bool(last_close < ll_entry.iloc[-1] and below_ma)
        signal = "long" if up else ("short" if dn else "hold")
        if lb.long_only and signal == "short":
            signal = "hold"
        out[coin] = {
            "signal": signal,
            # ``hold`` means no fresh entry.  Exit-channel signals are independent
            # and direction-specific; the engine must not conflate them.
            "exit_long": bool(last_close < ll_exit.iloc[-1]),
            "exit_short": bool(last_close > hh_exit.iloc[-1]),
            "entry_donchian": float(hh_entry.iloc[-1]) if pd.notna(hh_entry.iloc[-1]) else None,
            "entry_donchian_long": float(hh_entry.iloc[-1]) if pd.notna(hh_entry.iloc[-1]) else None,
            "entry_donchian_short": float(ll_entry.iloc[-1]) if pd.notna(ll_entry.iloc[-1]) else None,
            "exit_donchian_long": float(ll_exit.iloc[-1]) if pd.notna(ll_exit.iloc[-1]) else None,
            "exit_donchian_short": float(hh_exit.iloc[-1]) if pd.notna(hh_exit.iloc[-1]) else None,
            "atr": float(atr.iloc[-1]) if pd.notna(atr.iloc[-1]) else None,
        }
    return out


def evaluate_signals(
    snap: dict[str, Any],
    lookbacks: "TrendLookbacks | None" = None,
) -> dict[str, Any]:
    return {
        "BTC_grid": btc_signal(snap),
        "ETH_grid": eth_signal(snap),
        "SOL_grid": sol_signal(snap),
        "trend": trend_signals(snap, lookbacks),
    }
