"""Replay-only counterfactual policies.

These helpers intentionally do not modify live-engine semantics. They are
applied by ``replay_engine`` immediately after scheduled decisions are
resolved and before the engine chooses which leg gets the shared capital pool.
"""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any, Iterable

from .shadow_allocator import (
    DEFAULT_SHADOW_SWITCH_HYSTERESIS,
    SCORE_VERSION,
    shadow_preemption_decision,
)

GRID_COINS = ("BTC", "ETH", "SOL")
STRATEGY_LEGS = (
    "BTC_GRID",
    "ETH_GRID",
    "SOL_GRID",
    "BTC_TREND",
    "ETH_TREND",
    "SOL_TREND",
)


def normalize_only_strategy_leg(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).upper()
    if normalized not in STRATEGY_LEGS:
        raise ValueError(f"unknown strategy leg: {value}")
    return normalized


def apply_only_strategy_leg(engine: Any, *, only_strategy_leg: str) -> None:
    """Isolate one frozen strategy after causal signals have been calculated."""
    target = normalize_only_strategy_leg(only_strategy_leg)
    if target is None:
        return
    target_kind = "grid" if target.endswith("_GRID") else "trend"
    target_coin = target.split("_", 1)[0]

    for coin in GRID_COINS:
        allow_grid = target_kind == "grid" and coin == target_coin
        if allow_grid:
            continue
        signal = engine.grid_signal_cache.get(coin, {})
        if signal.get("deploy"):
            engine.grid_signal_cache[coin] = {
                **signal,
                "deploy": False,
                "reason": "replay_only_strategy_leg",
            }

    for coin, signal in list(engine.trend_signal_cache.items()):
        allow_trend = target_kind == "trend" and coin == target_coin
        if allow_trend:
            continue
        if engine.trend_leg is not None and engine.trend_leg.coin == coin:
            # An active leg owns its native exit semantics; a clean standalone
            # replay never creates this state for a disabled target coin.
            continue
        if signal.get("signal") in ("long", "short"):
            engine.trend_signal_cache[coin] = {
                **signal,
                "signal": "hold",
                "reason": "replay_only_strategy_leg",
            }


def normalize_disabled_grids(values: Iterable[str] | None) -> tuple[str, ...]:
    """Return a stable, de-duplicated grid-disable tuple in engine priority order."""
    disabled = {str(value).upper() for value in (values or ())}
    unknown = disabled.difference(GRID_COINS)
    if unknown:
        raise ValueError(f"unknown grid coins: {sorted(unknown)}")
    return tuple(coin for coin in GRID_COINS if coin in disabled)


def normalize_preempt_blocked_grids(values: Iterable[str] | None) -> tuple[str, ...]:
    """Return grid coins whose signals may not preempt an active trend."""
    blocked = {str(value).upper() for value in (values or ())}
    unknown = blocked.difference(GRID_COINS)
    if unknown:
        raise ValueError(f"unknown grid coins: {sorted(unknown)}")
    return tuple(coin for coin in GRID_COINS if coin in blocked)


def apply_grid_counterfactuals(
    engine: Any,
    *,
    disabled_grids: Iterable[str] | None = None,
    no_grid_preempt_trend: bool = False,
    no_grid_preempt_trend_for: Iterable[str] | None = None,
    now: datetime,
) -> list[dict[str, Any]]:
    """Apply replay-only grid admission counterfactuals to the current caches.

    ``disabled_grids`` removes selected grid strategies before allocator
    selection. ``no_grid_preempt_trend`` blocks every grid from taking K=1
    away from an active trend. ``no_grid_preempt_trend_for`` is the selective
    version: only the listed grid coins are blocked from preempting. Missed
    signals are invalidated immediately and are not queued for later entry.
    """
    disabled = set(normalize_disabled_grids(disabled_grids))
    selective_blocked = set(normalize_preempt_blocked_grids(no_grid_preempt_trend_for))
    blocked_from_preempt = set(GRID_COINS) if no_grid_preempt_trend else selective_blocked
    events: list[dict[str, Any]] = []
    trend_active = engine.trend_leg is not None

    for coin in GRID_COINS:
        signal = engine.grid_signal_cache.get(coin, {})
        if not signal.get("deploy"):
            continue

        reason: str | None = None
        event_type: str | None = None
        if coin in disabled:
            reason = "replay_grid_disabled"
            event_type = "counterfactual_grid_disabled"
        elif trend_active and coin in blocked_from_preempt:
            reason = "replay_grid_preempt_blocked"
            event_type = "counterfactual_grid_preempt_blocked"

        if reason is None or event_type is None:
            continue

        engine.grid_signal_cache[coin] = {
            **signal,
            "deploy": False,
            "reason": reason,
        }
        events.append(
            {
                "time": now.isoformat(),
                "type": event_type,
                "coin": coin,
                "scheduled_utc": signal.get("scheduled_utc"),
                "original_reason": signal.get("reason"),
            }
        )

    return events


def _shadow_observe_only_decision(reason: str) -> dict[str, Any]:
    return {
        "score_version": SCORE_VERSION,
        "candidate_score": None,
        "candidate_components": {},
        "trend_score": None,
        "trend_components": {},
        "score_delta": None,
        "hysteresis": DEFAULT_SHADOW_SWITCH_HYSTERESIS,
        "recommendation": "observe_only",
        "decision_reason": reason,
    }


def apply_shadow_v1_eth_hold_gate(
    engine: Any,
    *,
    now: datetime,
) -> list[dict[str, Any]]:
    """Apply the research-only shadow-v1 HOLD veto to a fresh ETH candidate.

    This policy is evaluated after scheduled signals are resolved and before
    the engine allocates its shared K=1 pool.  It reads only the active trend,
    current causal signal caches, and the current ticker; it never reads
    outcomes or replay-future state.
    """
    if engine.trend_leg is None or engine.grid_leg is not None:
        return []

    deployable = [
        coin
        for coin in GRID_COINS
        if engine.grid_signal_cache.get(coin, {}).get("deploy")
    ]
    if not deployable or deployable[0] != "ETH":
        return []

    trend_leg = engine.trend_leg
    active_trend_coin = str(getattr(trend_leg, "coin", "")).upper() or None
    candidate_signal = dict(engine.grid_signal_cache.get("ETH", {}))
    trend_signal = engine.trend_signal_cache.get(active_trend_coin, {})
    decision = _shadow_observe_only_decision("missing_causal_input")

    try:
        ticker = engine.execution.clients[active_trend_coin].get_ticker()
        trend_price = float(ticker.get("mid"))
        if not math.isfinite(trend_price) or not isinstance(trend_signal, dict):
            raise ValueError("invalid causal trend input")
        decision = shadow_preemption_decision(
            active_trend=trend_leg,
            trend_signal=dict(trend_signal),
            trend_price=trend_price,
            candidate_coin="ETH",
            candidate_signal=candidate_signal,
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        pass

    recommendation = decision.get("recommendation", "observe_only")
    suppressed_grid_coins: list[str] = []
    action = "PRODUCTION_PASSTHROUGH"
    if recommendation == "hold":
        action = "HOLD_INCUMBENT"
        eth_index = GRID_COINS.index("ETH")
        for coin in GRID_COINS[eth_index:]:
            signal = engine.grid_signal_cache.get(coin, {})
            if not signal.get("deploy"):
                continue
            engine.grid_signal_cache[coin] = {
                **signal,
                "deploy": False,
                "reason": "replay_shadow_v1_eth_hold",
            }
            suppressed_grid_coins.append(coin)

    event = {
        "time": now.isoformat(),
        "type": "counterfactual_shadow_v1_eth_hold_gate",
        "candidate_coin": "ETH",
        "active_trend_coin": active_trend_coin,
        "recommendation": recommendation,
        "action": action,
        "score_version": decision.get("score_version", SCORE_VERSION),
        "hysteresis": decision.get(
            "hysteresis",
            DEFAULT_SHADOW_SWITCH_HYSTERESIS,
        ),
        "candidate_score": decision.get("candidate_score"),
        "trend_score": decision.get("trend_score"),
        "score_delta": decision.get("score_delta"),
        "candidate_components": decision.get("candidate_components", {}),
        "trend_components": decision.get("trend_components", {}),
        "candidate_signal": candidate_signal,
        "trend_signal": dict(trend_signal) if isinstance(trend_signal, dict) else {},
        "scheduled_utc": candidate_signal.get("scheduled_utc"),
        "suppressed_grid_coins": suppressed_grid_coins,
    }
    return [event]


def scenario_slug(
    *,
    disabled_grids: Iterable[str] | None = None,
    no_grid_preempt_trend: bool = False,
    no_grid_preempt_trend_for: Iterable[str] | None = None,
    shadow_v1_eth_hold_gate: bool = False,
    only_strategy_leg: str | None = None,
) -> str:
    """Stable filename suffix for a replay scenario, empty for baseline."""
    parts: list[str] = []
    disabled = normalize_disabled_grids(disabled_grids)
    selective_blocked = normalize_preempt_blocked_grids(no_grid_preempt_trend_for)
    if disabled:
        parts.append("grid-off-" + "-".join(coin.lower() for coin in disabled))
    if no_grid_preempt_trend:
        parts.append("no-grid-preempt-trend")
    elif selective_blocked:
        parts.append("no-grid-preempt-trend-for-" + "-".join(coin.lower() for coin in selective_blocked))
    if shadow_v1_eth_hold_gate:
        parts.append("shadow-v1-eth-hold-gate")
    normalized_only = normalize_only_strategy_leg(only_strategy_leg)
    if normalized_only is not None:
        parts.append("only-strategy-leg-" + normalized_only.lower().replace("_", "-"))
    return "__" + "__".join(parts) if parts else ""
