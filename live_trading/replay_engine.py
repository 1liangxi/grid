"""Fast historical replay of the live engine, minute by minute."""

from __future__ import annotations

import json
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone
from types import MethodType
from typing import Any

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from live_trading.config import LiveConfig
from live_trading.engine import LiveEngine
from live_trading.historical_data import HistoricalDataProvider
from live_trading.mock_execution import MockExecution
from live_trading.execution_stress import STRESS_PROFILES, StressComparisonMockExecution
from live_trading import sol_model
from live_trading.replay_scenarios import (
    apply_grid_counterfactuals,
    apply_only_strategy_leg,
    apply_shadow_v1_eth_hold_gate,
    normalize_disabled_grids,
    normalize_only_strategy_leg,
    normalize_preempt_blocked_grids,
    scenario_slug,
    STRATEGY_LEGS,
)
from live_trading.scheduler import events_between


RISK_EVENT_TYPES = {"grid_risk_budget", "trend_risk_budget"}
DEFAULT_EXECUTION_PROFILE = "legacy_mock_compatible"
EXECUTION_FACTORY = MockExecution
REPORT_PATH_OVERRIDE: str | None = None
INCLUDE_FILL_TRACE = False
# The coins the replay builds data and funding series for. Kept in one place so
# the report's coverage block and the funding wiring cannot disagree about which
# symbols this run depends on.
REPLAY_COINS = ("BTC", "ETH", "SOL")


def _start_trend_with_attribution(
    *,
    engine: Any,
    original_start_trend: Any,
    coin: str,
    signal: dict[str, Any],
    execution: Any,
    replay_now: Any,
    active_attribution: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
) -> Any:
    """Instrument only a real ``None -> TrendLeg`` state transition."""
    before_leg = engine.trend_leg
    equity_before = execution.equity()
    result = original_start_trend(coin, signal)
    after_leg = engine.trend_leg
    if before_leg is None and after_leg is not None:
        active_attribution["trend"] = {
            "strategy": f"{coin}_trend",
            "coin": coin,
            "kind": "trend",
            "side": signal.get("signal"),
            "start": replay_now.isoformat(),
            # Capture before the market entry so entry taker fees belong
            # to this trend leg.
            "equity_before": equity_before,
        }
        events.append(
            {
                "time": replay_now.isoformat(),
                "type": "trend_start",
                "coin": coin,
                "signal": signal,
            }
        )
    return result


def _close_active_trend_attribution(
    *,
    coin: Any,
    reason: Any,
    replay_now: Any,
    execution: Any,
    active_attribution: dict[str, dict[str, Any]],
    contributions: list[dict[str, Any]],
    events: list[dict[str, Any]],
    lifecycle_violations: list[dict[str, Any]],
) -> bool:
    """Close one active trend episode from the engine's real stop event."""
    attr = active_attribution.get("trend")
    if attr is None:
        lifecycle_violations.append(
            {
                "type": "trend_stop_without_active_attribution",
                "coin": coin,
                "reason": reason,
                "time": replay_now.isoformat(),
            }
        )
        return False
    if attr.get("coin") != coin:
        lifecycle_violations.append(
            {
                "type": "trend_stop_coin_mismatch",
                "active_coin": attr.get("coin"),
                "event_coin": coin,
                "reason": reason,
                "time": replay_now.isoformat(),
            }
        )
        return False
    contribution = execution.equity() - float(attr["equity_before"])
    contributions.append(
        {
            **attr,
            "end": replay_now.isoformat(),
            "reason": reason,
            "contribution_usd": contribution,
            "return_on_initial_pct": contribution / execution.initial_equity * 100.0,
        }
    )
    active_attribution.pop("trend")
    events.append(
        {
            "time": replay_now.isoformat(),
            "type": "trend_stop",
            "coin": coin,
            "reason": reason,
            "contribution_usd": contribution,
        }
    )
    return True


def _validate_trend_tick_lifecycle(
    *,
    before_leg: Any,
    after_leg: Any,
    tick_events: list[dict[str, Any]],
    lifecycle_violations: list[dict[str, Any]],
) -> None:
    """Validate trend state transitions without changing engine control flow."""
    starts = [event for event in tick_events if event.get("type") == "trend_start"]
    stops = [event for event in tick_events if event.get("type") == "trend_stop"]
    before_coin = getattr(before_leg, "coin", None) if before_leg is not None else None
    after_coin = getattr(after_leg, "coin", None) if after_leg is not None else None
    if before_leg is not None and after_leg is None:
        matching_stops = [event for event in stops if event.get("coin") == before_coin]
        if len(matching_stops) != 1:
            lifecycle_violations.append(
                {
                    "type": "trend_active_to_none_without_exact_stop",
                    "before_coin": before_coin,
                    "stop_count": len(matching_stops),
                }
            )
    elif before_leg is None and after_leg is not None:
        if len(starts) != 1:
            lifecycle_violations.append(
                {
                    "type": "trend_none_to_active_without_exact_start",
                    "after_coin": after_coin,
                    "start_count": len(starts),
                }
            )
    elif before_leg is not None and after_leg is not None:
        if before_coin != after_coin:
            lifecycle_violations.append(
                {
                    "type": "trend_active_to_different_active",
                    "before_coin": before_coin,
                    "after_coin": after_coin,
                }
            )
        elif starts:
            lifecycle_violations.append(
                {
                    "type": "trend_active_same_active_with_new_start",
                    "coin": before_coin,
                    "start_count": len(starts),
                }
            )
    elif starts or stops:
        lifecycle_violations.append(
            {
                "type": "trend_events_without_state_transition",
                "start_count": len(starts),
                "stop_count": len(stops),
            }
        )


def _canonicalize_replay_open_orders(
    open_orders: dict[str, list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    """Normalize only volatile comparison-profile stop IDs for report bytes."""
    normalized: dict[str, list[dict[str, Any]]] = {}
    for coin, orders in open_orders.items():
        canonical_stop = f"wkg-sl-{coin}"
        rows: list[dict[str, Any]] = []
        for order in orders:
            row = dict(order)
            identity = str(row.get("clOrdID") or "")
            if identity.startswith(f"{canonical_stop}-"):
                row["clOrdID"] = canonical_stop
            rows.append(row)
        normalized[coin] = rows
    return normalized


def execution_factory_for_profile(profile: str):
    """Resolve an explicit replay execution profile.

    The CLI defaults to the lifecycle-compatible comparison shim because current
    LiveEngine trend entry/stop semantics require methods that plain MockExecution
    intentionally does not implement. `default_mock` remains available only as an
    explicit diagnostic profile.
    """
    if profile == "legacy_mock_compatible":
        from live_trading.execution_comparison import ComparisonMockExecution

        return ComparisonMockExecution
    if profile == "default_mock":
        return MockExecution
    raise ValueError(f"unknown execution profile: {profile}")


def _handle_replay_tick_error(
    events: list[dict[str, Any]],
    replay_now: Any,
    exc: Exception,
    *,
    continue_on_error: bool,
) -> bool:
    """Record a tick exception and fail closed unless explicitly diagnostic."""
    message = f"{type(exc).__name__}: {exc}"
    events.append({"time": replay_now.isoformat(), "type": "error", "error": message})
    if not continue_on_error:
        raise RuntimeError(f"replay tick failed at {replay_now.isoformat()}: {message}") from exc
    return len(events) > 250


def stress_execution_factory(profile: str):
    """Factory for a stress backend that keeps the shared execution contract.

    `main` constructs every backend as ``factory(cfg, funding_mode=...)``, so a
    stress factory without that keyword breaks every non-none stress profile at
    construction -- which is what happened when `funding_mode` was added to the
    plain factory only (recheck finding R6). The keyword is forwarded rather than
    ignored: a stress run on a different funding model would not be comparable with
    the plain runs it exists to stress.
    """

    def factory(cfg: Any, *, funding_mode: str = "directional"):
        return StressComparisonMockExecution(cfg, profile, funding_mode=funding_mode)

    return factory


def _configure_replay_provenance(args: argparse.Namespace) -> None:
    """Forward the explicit replay DB only when provenance tracing is enabled."""
    if (
        args.model_dir is not None
        or args.provenance_trace is not None
        or args.dataset_cache_dir is not None
    ):
        sol_model.configure_replay_provenance(
            model_dir=args.model_dir,
            provenance_path=args.provenance_trace,
            dataset_cache_dir=args.dataset_cache_dir,
            market_db_path=args.market_db,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2025-06-01")
    parser.add_argument("--end", default="2025-07-01")
    parser.add_argument("--report-path", default=None, help="opt-in report output path")
    parser.add_argument("--config-path", default=None, help="opt-in runtime config path")
    parser.add_argument("--market-db", default=None, help="opt-in historical market DB path")
    parser.add_argument("--model-dir", default=None, help="opt-in SOL model cache directory")
    parser.add_argument("--dataset-cache-dir", default=None, help="opt-in derived feature dataset cache directory")
    parser.add_argument("--provenance-trace", default=None, help="opt-in SOL model usage trace path")
    parser.add_argument(
        "--execution-profile",
        choices=("default_mock", "legacy_mock_compatible"),
        default=DEFAULT_EXECUTION_PROFILE,
        help=(
            "replay execution semantics; defaults to the lifecycle-compatible shim; "
            "default_mock is diagnostic-only and may not support current trend lifecycle"
        ),
    )
    parser.add_argument(
        "--funding-mode",
        choices=("directional", "legacy_absolute"),
        default="directional",
        help=(
            "funding cash-flow model; 'directional' (default) charges a long a "
            "positive rate and pays a short, using the real per-coin funding series; "
            "'legacy_absolute' reproduces the stored reports, which charged both "
            "sides abs(quantity) x rate (audit finding F10)"
        ),
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="diagnostic only: record tick exceptions and continue instead of failing the replay",
    )
    parser.add_argument(
        "--legacy-live",
        action="store_true",
        help="replay the pre-fix live-engine behavior without reverting production code",
    )
    parser.add_argument(
        "--disable-grid",
        action="append",
        choices=("BTC", "ETH", "SOL"),
        type=str.upper,
        default=[],
        help="replay-only ablation: disable the selected grid strategy; may be repeated",
    )
    parser.add_argument(
        "--no-grid-preempt-trend",
        action="store_true",
        help=(
            "replay-only ablation: if a trend leg owns K=1 when a grid decision arrives, "
            "treat that grid opportunity as missed instead of force-closing the trend"
        ),
    )
    parser.add_argument(
        "--execution-stress-profile",
        choices=tuple(STRESS_PROFILES),
        default="none",
        help="replay-only synthetic execution stress profile",
    )
    parser.add_argument(
        "--no-grid-preempt-trend-for",
        action="append",
        choices=("BTC", "ETH", "SOL"),
        type=str.upper,
        default=[],
        help=(
            "replay-only selective ablation: only the selected grid coin may not "
            "preempt an active trend; may be repeated"
        ),
    )
    parser.add_argument(
        "--shadow-v1-eth-hold-gate",
        action="store_true",
        help=(
            "replay-only research policy: use the frozen shadow-v1 recommendation "
            "as an ETH HOLD veto while a trend owns K=1"
        ),
    )
    parser.add_argument(
        "--only-strategy-leg",
        choices=STRATEGY_LEGS,
        default=None,
        help="replay-only isolation for one frozen strategy leg",
    )
    args = parser.parse_args()
    global REPORT_PATH_OVERRIDE
    REPORT_PATH_OVERRIDE = args.report_path
    _configure_replay_provenance(args)
    global EXECUTION_FACTORY
    if args.execution_stress_profile != "none":
        if args.execution_profile != "legacy_mock_compatible":
            parser.error(
                "non-none execution stress requires legacy_mock_compatible execution_profile"
            )
        EXECUTION_FACTORY = stress_execution_factory(args.execution_stress_profile)
    else:
        EXECUTION_FACTORY = execution_factory_for_profile(args.execution_profile)
    disabled_grids = normalize_disabled_grids(args.disable_grid)
    preempt_blocked_grids = normalize_preempt_blocked_grids(args.no_grid_preempt_trend_for)
    only_strategy_leg = normalize_only_strategy_leg(args.only_strategy_leg)
    if only_strategy_leg is not None and (
        disabled_grids
        or args.no_grid_preempt_trend
        or preempt_blocked_grids
        or args.shadow_v1_eth_hold_gate
    ):
        parser.error(
            "--only-strategy-leg is mutually exclusive with other replay scenarios"
        )
    scenario_active = bool(
        disabled_grids
        or args.no_grid_preempt_trend
        or preempt_blocked_grids
        or args.shadow_v1_eth_hold_gate
        or only_strategy_leg
    )

    cfg = LiveConfig.load(args.config_path)
    start = pd.Timestamp(args.start, tz="UTC")
    end = pd.Timestamp(args.end, tz="UTC")

    global replay_now
    replay_now = start.to_pydatetime()

    hist = HistoricalDataProvider(start, end, db_path=args.market_db)
    execution = EXECUTION_FACTORY(cfg, funding_mode=args.funding_mode)
    # The real per-coin funding series, when the provider has one: a fixed
    # baseline rate is not a conservative stand-in, because real funding changes
    # sign (audit finding F10).
    set_series = getattr(execution, "set_funding_series", None)
    if set_series is not None:
        for coin in REPLAY_COINS:
            series = getattr(hist, "funding", {}).get(coin)
            if series is not None:
                set_series(coin, series)
    engine = LiveEngine(
        cfg,
        dry_run=False,
        guard=hist,
        execution=execution,
        persist_state=False,
        restore_state=False,
        enable_notifications=False,
    )
    engine.last_eval_utc = start.to_pydatetime()
    engine._now = lambda: replay_now  # noqa: E731
    # Confirmation backoff measures real exchange propagation latency. The replay
    # execution backend is a deterministic in-process simulator, so that latency
    # does not exist here; blocking on it turns a safety poll designed for once
    # per 120s of live time into hours of wall-clock sleep across the window
    # (measured: 717 calls and 362s of sleep per trend-active day). Observation
    # counting is unaffected, so confirmation semantics are unchanged.
    engine._pause_hook = lambda _seconds: None

    if args.legacy_live:
        # Reproduce the behavior of engine.py before the parity/safety fixes.
        # This is intentionally local to replay; production code stays fixed.
        engine._trend_should_exit = lambda leg, signal: signal.get("signal") == "hold"

        def legacy_stop_grid(self, reason: str, stop_price: float | None = None) -> None:
            if self.grid_leg is None:
                return
            coin = self.grid_leg.coin
            self._cancel_all(coin)
            self._flatten(coin)
            self.logger.event("grid_stop", coin=coin, reason=reason)
            self.grid_leg = None

        def legacy_check_grid_risk(self) -> None:
            leg = self.grid_leg
            if leg is None:
                return
            bars = self._risk_bars(leg.coin)
            if bars.empty:
                return
            bars = bars.sort_values("ts_utc")
            close = float(bars["close"].iloc[-1])
            lower = leg.anchor * (1 - leg.width / 2)
            upper = leg.anchor * (1 + leg.width / 2)
            if close < lower * (1 - leg.disaster_stop) or close > upper * (1 + leg.disaster_stop):
                self._stop_grid("disaster_stop")
                return
            if leg.min_hours is None:
                return
            session_bars = bars[bars.index >= pd.Timestamp(leg.started_at)]
            if len(session_bars) < 2:
                return
            elapsed_h = (bars.index[-1] - pd.Timestamp(leg.started_at)).total_seconds() / 3600.0
            prices = session_bars["close"].astype(float)
            realized_range = (prices.max() - prices.min()) / prices.iloc[-1]
            log_rets = np.log(prices / prices.shift(1)).dropna()
            er = float(abs(log_rets.sum()) / log_rets.abs().sum()) if log_rets.abs().sum() > 0 else 0.0
            if (
                elapsed_h >= leg.min_hours
                or realized_range >= leg.rng72 * leg.range_mult
                or er > leg.er_max
            ):
                self._stop_grid("early_stop")

        engine._stop_grid = MethodType(legacy_stop_grid, engine)
        engine._check_grid_risk = MethodType(legacy_check_grid_risk, engine)

    events: list[dict[str, Any]] = []
    active_attribution: dict[str, dict[str, Any]] = {}
    contributions: list[dict[str, Any]] = []
    lifecycle_violations: list[dict[str, Any]] = []
    # Minutes on which a coin had no usable bar: either its coverage had not
    # started or it had already ended. Reported so a window that traded on a
    # shorter history than it claims is visible (audit finding F09).
    stale_bar_skips: dict[str, int] = {}

    # Keep the persistent structured log, but also mirror risk-budget decisions
    # into the replay report.  This makes the JSON self-contained for audits and
    # avoids requiring a side-channel scan of output/logs/live_events.jsonl.
    original_log_event = engine.logger.event

    def replay_log_event(kind: str, *event_args: Any, **event_kwargs: Any) -> Any:
        result = original_log_event(kind, *event_args, **event_kwargs)
        if kind in RISK_EVENT_TYPES:
            events.append(
                {
                    "time": replay_now.isoformat(),
                    "type": kind,
                    **event_kwargs,
                }
            )
        elif kind == "trend_stop":
            coin = event_kwargs.get("coin")
            reason = event_kwargs.get("reason")
            if not isinstance(coin, str) or not isinstance(reason, str):
                lifecycle_violations.append(
                    {
                        "type": "malformed_trend_stop_event",
                        "coin": coin,
                        "reason": reason,
                        "time": replay_now.isoformat(),
                    }
                )
            else:
                _close_active_trend_attribution(
                    coin=coin,
                    reason=reason,
                    replay_now=replay_now,
                    execution=execution,
                    active_attribution=active_attribution,
                    contributions=contributions,
                    events=events,
                    lifecycle_violations=lifecycle_violations,
                )
        return result

    engine.logger.event = replay_log_event

    # Counterfactuals are replay-only and are applied after scheduled signals
    # are evaluated but before low_freq_tick allocates the shared K=1 pool.
    # The baseline path is left untouched when no scenario flag is supplied.
    if scenario_active:
        original_evaluate_due_events = engine._evaluate_due_events

        def evaluate_due_events_with_counterfactuals() -> None:
            original_evaluate_due_events()
            events.extend(
                apply_grid_counterfactuals(
                    engine,
                    disabled_grids=disabled_grids,
                    no_grid_preempt_trend=args.no_grid_preempt_trend,
                    no_grid_preempt_trend_for=preempt_blocked_grids,
                    now=replay_now,
                )
            )
            if args.shadow_v1_eth_hold_gate:
                events.extend(
                    apply_shadow_v1_eth_hold_gate(
                        engine,
                        now=replay_now,
                    )
                )
            if only_strategy_leg is not None:
                apply_only_strategy_leg(
                    engine,
                    only_strategy_leg=only_strategy_leg,
                )

        engine._evaluate_due_events = evaluate_due_events_with_counterfactuals

    original_start_grid = engine._start_grid
    original_stop_grid = engine._stop_grid
    original_start_trend = engine._start_trend
    original_stop_trend = engine._stop_trend

    def start_grid(coin, signal):
        effective_signal = dict(signal)
        if args.legacy_live and coin == "ETH":
            effective_signal.pop("rng72", None)
        if args.legacy_live and coin == "SOL":
            # The old SOL live signal did not expose width/rng72, so the
            # engine fell back to a fixed 3% grid.
            effective_signal.pop("rng72", None)
            effective_signal.pop("width", None)
        result = original_start_grid(coin, effective_signal)
        if engine.grid_leg is not None:
            if args.legacy_live:
                # The old default low-frequency loop never closed a grid at
                # its weekly/3-day boundary.
                engine.grid_leg.scheduled_end_at = end.to_pydatetime() + timedelta(days=3650)
            active_attribution["grid"] = {
                "strategy": f"{coin}_grid",
                "coin": coin,
                "kind": "grid",
                "start": replay_now.isoformat(),
                # Grid startup only places resting orders, so no entry fee has
                # been paid yet.  Equity after startup is the correct base.
                "equity_before": execution.equity(),
            }
            events.append({
                "time": replay_now.isoformat(),
                "type": "grid_start",
                "coin": coin,
                "signal": effective_signal,
            })
        return result

    def stop_grid(reason, **kwargs):
        coin = engine.grid_leg.coin if engine.grid_leg is not None else None
        result = original_stop_grid(reason, **kwargs)
        attr = active_attribution.pop("grid", None)
        contribution = None
        if attr is not None:
            contribution = execution.equity() - float(attr["equity_before"])
            contributions.append({
                **attr,
                "end": replay_now.isoformat(),
                "reason": reason,
                "contribution_usd": contribution,
                "return_on_initial_pct": contribution / execution.initial_equity * 100.0,
            })
        if engine.grid_leg is not None:
            events.append({
                "time": replay_now.isoformat(),
                "type": "grid_stop",
                "coin": coin,
                "reason": reason,
                "contribution_usd": contribution,
            })
        elif coin is not None:
            events.append({
                "time": replay_now.isoformat(),
                "type": "grid_stop",
                "coin": coin,
                "reason": reason,
                "contribution_usd": contribution,
            })
        return result

    def start_trend(coin, signal):
        return _start_trend_with_attribution(
            engine=engine,
            original_start_trend=original_start_trend,
            coin=coin,
            signal=signal,
            execution=execution,
            replay_now=replay_now,
            active_attribution=active_attribution,
            events=events,
        )

    def stop_trend(reason):
        # Attribution closes from the production logger's real trend_stop
        # lifecycle event.  Keeping this wrapper as a pure delegation avoids
        # double-closing explicit stops.
        return original_stop_trend(reason)

    engine._start_grid = start_grid
    engine._stop_grid = stop_grid
    engine._start_trend = start_trend
    engine._stop_trend = stop_trend

    scheduled = events_between(start.to_pydatetime(), end.to_pydatetime())
    sol_model.set_scheduled_sol_decision_count(
        sum(kind == "grid" and coin == "SOL" for kind, coin, _ in scheduled)
    )
    scheduled_times = [t for _, _, t in scheduled]
    event_idx = 0
    times = pd.date_range(start, end, freq="1min", inclusive="left")
    for i, t in enumerate(times):
        replay_now = t.to_pydatetime()
        # The provider judges coverage against the simulated clock, not against
        # the window end (audit finding F09).
        hist.now = replay_now
        is_scheduled = False
        while event_idx < len(scheduled_times) and scheduled_times[event_idx] <= replay_now:
            event_idx += 1
            is_scheduled = True
        has_active = engine.grid_leg is not None or engine.trend_leg is not None
        if not is_scheduled and not has_active and not engine.pending_decisions:
            continue
        for coin in ("BTC", "ETH", "SOL"):
            bar = hist.risk_bar(coin, replay_now)
            if bar:
                set_time = getattr(execution, "set_replay_time", None)
                if set_time is not None:
                    set_time(replay_now)
                engine.execution.set_bar(coin, bar)
            else:
                # This coin's minute coverage has not started or has ended.
                # Skipping the feed instead of re-feeding the last bar forever is
                # what stops a stale bar from deciding fills and accruing funding
                # again and again; the skip is counted so the report can say the
                # window was short (audit finding F09).
                stale_bar_skips[coin] = stale_bar_skips.get(coin, 0) + 1
        execution.record_equity(replay_now)
        should_tick = is_scheduled or bool(engine.pending_decisions) or (has_active and i % 2 == 0)
        if not should_tick:
            continue
        trend_before_tick = engine.trend_leg
        events_before_tick = len(events)
        try:
            engine.low_freq_tick()
        except Exception as exc:  # noqa: BLE001
            if _handle_replay_tick_error(
                events,
                replay_now,
                exc,
                continue_on_error=args.continue_on_error,
            ):
                break
        else:
            _validate_trend_tick_lifecycle(
                before_leg=trend_before_tick,
                after_leg=engine.trend_leg,
                tick_events=events[events_before_tick:],
                lifecycle_violations=lifecycle_violations,
            )

    # Keep open-leg support so attribution remains complete for arbitrary windows.
    for kind, attr in list(active_attribution.items()):
        contribution = execution.equity() - float(attr["equity_before"])
        contributions.append({
            **attr,
            "end": end.isoformat(),
            "reason": "report_window_end_open",
            "open": True,
            "contribution_usd": contribution,
            "return_on_initial_pct": contribution / execution.initial_equity * 100.0,
        })

    by_strategy: dict[str, dict[str, Any]] = {}
    for row in contributions:
        name = str(row["strategy"])
        bucket = by_strategy.setdefault(
            name,
            {
                "legs": 0,
                "contribution_usd": 0.0,
                "return_on_initial_pct": 0.0,
                "stop_count": 0,
                "early_stop_count": 0,
                "exit_reasons": {},
            },
        )
        bucket["legs"] += 1
        bucket["contribution_usd"] += float(row["contribution_usd"])
        bucket["return_on_initial_pct"] += float(row["return_on_initial_pct"])
        reason = str(row.get("reason") or "unknown")
        bucket["exit_reasons"][reason] = bucket["exit_reasons"].get(reason, 0) + 1
        if reason in {"disaster_stop", "stop_loss", "native_sl_filled"}:
            bucket["stop_count"] += 1
        if reason == "early_stop":
            bucket["early_stop_count"] += 1
    for bucket in by_strategy.values():
        bucket["contribution_usd"] = round(bucket["contribution_usd"], 4)
        bucket["return_on_initial_pct"] = round(bucket["return_on_initial_pct"], 4)

    performance = execution.metrics()
    attributed = sum(float(row["contribution_usd"]) for row in contributions)
    account_change = float(performance["final_equity"]) - float(performance["initial_equity"])
    risk_events = [event for event in events if event.get("type") in RISK_EVENT_TYPES]
    final_open_orders = execution.get_open_orders()
    if args.execution_profile == "legacy_mock_compatible":
        final_open_orders = _canonicalize_replay_open_orders(final_open_orders)
    report = {
        "mode": "legacy_live_replay" if args.legacy_live else "fast_historical_replay",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "event_count": len(events),
        "grid_starts": sum(e["type"] == "grid_start" for e in events),
        "grid_stops": sum(e["type"] == "grid_stop" for e in events),
        "trend_starts": sum(e["type"] == "trend_start" for e in events),
        "trend_stops": sum(e["type"] == "trend_stop" for e in events),
        "errors": sum(e["type"] == "error" for e in events),
        # `errors` counts only what reached the replay's event stream. The engine
        # catches phase failures, logs them and carries on, so a report could
        # read as clean while, say, the grid reconcile or the monitor failed on
        # every tick (audit finding F11). These come from the logger's own funnel,
        # so every phase is covered without a per-call-site list to maintain.
        "internal_errors": dict(sorted(getattr(engine.logger, "error_counts", {}).items())),
        "internal_error_count": int(getattr(engine.logger, "error_count", 0)),
        "stale_bar_skips": dict(sorted(stale_bar_skips.items())),
        # Which funding model produced these numbers. The two are not
        # interchangeable: `legacy_absolute` is the model the stored reports used
        # (both sides charged), `directional` follows the usual settlement.
        "funding_mode": getattr(execution, "funding_mode", None),
        # Did the input actually cover the window this report claims to replay?
        # A window whose minute history ends days early used to be invisible in
        # the artifact, which is how a stored result could read as a full-window
        # replay while its last days ran on a bar that had stopped arriving
        # (audit finding F09; the coverage question is item 5's).
        "data_coverage": hist.window_coverage(REPLAY_COINS, start, end),
        "lifecycle_violations": len(lifecycle_violations),
        "lifecycle_violation_details": lifecycle_violations,
        "risk_budget": {
            "events": len(risk_events),
            "grid_events": sum(e["type"] == "grid_risk_budget" for e in risk_events),
            "trend_events": sum(e["type"] == "trend_risk_budget" for e in risk_events),
            "capped": sum(bool(e.get("capped")) for e in risk_events),
        },
        "performance": performance,
        "final_positions": execution.get_positions(),
        "final_open_orders": final_open_orders,
        "attribution": {
            "by_strategy": by_strategy,
            "legs": contributions,
            "attributed_usd": round(attributed, 4),
            "account_change_usd": round(account_change, 4),
            "reconciliation_error_usd": round(attributed - account_change, 8),
        },
        "events": events,
    }
    if INCLUDE_FILL_TRACE:
        get_trace = getattr(execution, "get_fill_trace", None)
        if get_trace is not None:
            report["fill_trace"] = get_trace()
    if scenario_active:
        report["scenario"] = {
            "disabled_grids": list(disabled_grids),
            "no_grid_preempt_trend": bool(args.no_grid_preempt_trend),
            "no_grid_preempt_trend_for": list(preempt_blocked_grids),
            "shadow_v1_eth_hold_gate": bool(args.shadow_v1_eth_hold_gate),
            "only_strategy_leg": only_strategy_leg,
            "semantics": (
                "disabled grids are filtered before K=1 allocation; globally or selectively blocked grid "
                "signals arriving while a trend owns K=1 are invalidated immediately and are not queued "
                "for later entry; the shadow-v1 ETH HOLD gate is research-only and otherwise passes "
                "through the production allocator"
            ),
        }
    if args.execution_stress_profile != "none":
        report["execution_stress_profile"] = args.execution_stress_profile
        report["stress_parameters"] = dict(
            STRESS_PROFILES[args.execution_stress_profile]
        )
        report["synthetic"] = True
        report["calibrated_to_exchange"] = False

    suffix = scenario_slug(
        disabled_grids=disabled_grids,
        no_grid_preempt_trend=args.no_grid_preempt_trend,
        no_grid_preempt_trend_for=preempt_blocked_grids,
        shadow_v1_eth_hold_gate=args.shadow_v1_eth_hold_gate,
        only_strategy_leg=only_strategy_leg,
    )
    report_base = "legacy_live_engine_replay_report" if args.legacy_live else "live_engine_replay_report"
    if REPORT_PATH_OVERRIDE:
        out_path = os.path.abspath(REPORT_PATH_OVERRIDE)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
    else:
        out_dir = os.path.join(ROOT, "output")
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"{report_base}{suffix}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)
    sol_model.write_model_usage_trace()

    print(json.dumps(
        {k: v for k, v in report.items() if k != "events"},
        ensure_ascii=False,
        indent=2,
        default=str,
    ))
    print(f"report={out_path}")


if __name__ == "__main__":
    main()
