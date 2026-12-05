"""Pure builder for non-intervening prospective shadow observations."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Mapping

from tools.replay_provenance import canonical_json_bytes

from .shadow_allocator import shadow_preemption_decision


CANDIDATE = "SHADOW_V1_ETH_HOLD_GATE"
POLICY_VERSION = "shadow-v1-eth-hold-gate-v1"
OBSERVATION_SCHEMA_VERSION = "1.0"
EVENT_KIND = "prospective_shadow_v1_eth_preemption"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def _observation_id(
    *,
    scheduled_utc: Any,
    active_trend_coin: Any,
    active_trend_side: Any,
    active_trend_started_at: Any,
) -> str:
    identity = {
        "policy_version": POLICY_VERSION,
        "candidate_coin": "ETH",
        "candidate_scheduled_utc": _iso(scheduled_utc),
        "active_trend_coin": active_trend_coin,
        "active_trend_side": active_trend_side,
        "active_trend_started_at": _iso(active_trend_started_at),
    }
    return hashlib.sha256(canonical_json_bytes(identity)).hexdigest()


def _candidate_signal(signal: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: signal.get(key)
        for key in (
            "deploy",
            "n_cross",
            "ch_slope",
            "n_cross_q",
            "ch_slope_q",
            "pos10",
            "rng72",
            "width",
            "scheduled_utc",
        )
    }


def _trend_signal(signal: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: signal.get(key)
        for key in (
            "signal",
            "atr",
            "exit_long",
            "exit_short",
            "exit_donchian_long",
            "exit_donchian_short",
        )
    }


def build_prospective_shadow_observation(
    *,
    active_trend: Any,
    trend_signal: Mapping[str, Any] | None,
    candidate_signal: Mapping[str, Any] | None,
    trend_price: float | None,
    observed_utc: datetime,
) -> dict[str, Any]:
    """Build one observation from current causal state without mutating it."""
    candidate = _candidate_signal(candidate_signal or {})
    trend = _trend_signal(trend_signal or {})
    active_trend_coin = getattr(active_trend, "coin", None)
    active_trend_side = getattr(active_trend, "side", None)
    active_trend_started_at = getattr(active_trend, "started_at", None)
    scheduled_utc = candidate.get("scheduled_utc")

    decision = shadow_preemption_decision(
        active_trend=active_trend,
        trend_signal=dict(trend_signal or {}),
        trend_price=trend_price,
        candidate_coin="ETH",
        candidate_signal=dict(candidate_signal or {}),
    )
    recommendation = decision["recommendation"]
    candidate_action = (
        "HOLD_INCUMBENT"
        if recommendation == "hold"
        else "PRODUCTION_PASSTHROUGH"
    )
    age_hours: float | None = None
    if isinstance(active_trend_started_at, datetime):
        age_hours = round(
            max(
                0.0,
                (observed_utc.astimezone(timezone.utc) - active_trend_started_at.astimezone(timezone.utc)).total_seconds()
                / 3600.0,
            ),
            6,
        )
    return {
        "observation_schema_version": OBSERVATION_SCHEMA_VERSION,
        "candidate": CANDIDATE,
        "policy_version": POLICY_VERSION,
        "observation_id": _observation_id(
            scheduled_utc=scheduled_utc,
            active_trend_coin=active_trend_coin,
            active_trend_side=active_trend_side,
            active_trend_started_at=active_trend_started_at,
        ),
        "scheduled_utc": scheduled_utc,
        "observed_utc": observed_utc.astimezone(timezone.utc).isoformat(),
        "candidate_coin": "ETH",
        "active_trend": {
            "coin": active_trend_coin,
            "side": active_trend_side,
            "entry": getattr(active_trend, "entry", None),
            "stop": getattr(active_trend, "stop", None),
            "qty": getattr(active_trend, "qty", None),
            "started_at": _iso(active_trend_started_at),
            "age_hours": age_hours,
        },
        "trend_price": trend_price,
        "candidate_signal": candidate,
        "trend_signal": trend,
        "shadow_decision": {
            key: decision.get(key)
            for key in (
                "score_version",
                "hysteresis",
                "candidate_score",
                "candidate_components",
                "candidate_score_valid",
                "candidate_score_reason",
                "trend_score",
                "trend_components",
                "trend_score_valid",
                "trend_score_reason",
                "score_delta",
                "recommendation",
            )
        },
        "production_intent": "PREEMPT_TREND_FOR_ETH_GRID",
        "candidate_action": candidate_action,
        "intervention_applied": False,
        "outcome_known": False,
        "evidence_classification": "PROSPECTIVE_SHADOW_OBSERVATION",
    }
