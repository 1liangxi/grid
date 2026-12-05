"""Explainable shadow allocator diagnostics.

This module never changes live allocation.  It turns already-causal/frozen
signals into normalized admission/continuation margins so replay and shadow
logging can compare a fresh grid candidate with an active trend leg.

The scores are deliberately not expected-return forecasts.  Each score is the
weakest normalized safety/admission margin among the underlying strategy's
existing conditions.  The fixed hysteresis band is a diagnostic convention,
not a parameter fitted on replay PnL.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL

DEFAULT_SHADOW_SWITCH_HYSTERESIS = 0.10
SCORE_VERSION = "weakest_normalized_margin_v1"


@dataclass(frozen=True)
class ShadowScore:
    value: float | None
    components: dict[str, float]
    valid: bool
    reason: str | None = None


def _finite(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _valid_score(components: dict[str, float]) -> ShadowScore:
    if not components:
        return ShadowScore(None, {}, False, "no_components")
    clipped = {key: _clip01(value) for key, value in components.items()}
    return ShadowScore(min(clipped.values()), clipped, True, None)


def grid_admission_score(coin: str, signal: dict[str, Any]) -> ShadowScore:
    """Return the weakest normalized margin of an already-deployable grid signal."""
    coin = str(coin).upper()
    if not signal.get("deploy"):
        return ShadowScore(None, {}, False, "grid_not_deployable")

    if coin == "BTC":
        rng72 = _finite(signal.get("rng72"))
        pw_er = _finite(signal.get("pw_er"))
        if rng72 is None or pw_er is None:
            return ShadowScore(None, {}, False, "missing_btc_score_inputs")
        # BTC range gate is [3%, 6%].  A value at either boundary has zero
        # interior margin; the midpoint (4.5%) has full range margin.
        range_margin = min((rng72 - 0.03) / 0.015, (0.06 - rng72) / 0.015)
        er_margin = (0.45 - pw_er) / 0.45
        return _valid_score({"range_margin": range_margin, "er_margin": er_margin})

    if coin == "ETH":
        n_cross_q = _finite(signal.get("n_cross_q"))
        ch_slope_q = _finite(signal.get("ch_slope_q"))
        pos10 = _finite(signal.get("pos10"))
        rng72 = _finite(signal.get("rng72"))
        if None in {n_cross_q, ch_slope_q, pos10, rng72}:
            return ShadowScore(None, {}, False, "missing_eth_score_inputs")
        return _valid_score(
            {
                "cross_margin": (n_cross_q - 0.60) / 0.40,
                "slope_margin": (0.40 - ch_slope_q) / 0.40,
                "position_margin": (0.90 - pos10) / 0.90,
                "range_margin": (0.06 - rng72) / 0.06,
            }
        )

    if coin == "SOL":
        probability = _finite(signal.get("probability"))
        threshold = _finite(signal.get("threshold"))
        edge_ok = bool(signal.get("validation_edge_ok"))
        if probability is None or threshold is None:
            return ShadowScore(None, {}, False, "missing_sol_score_inputs")
        if not edge_ok:
            return ShadowScore(None, {}, False, "sol_validation_edge_not_positive")
        denominator = max(1.0 - threshold, 1e-12)
        probability_margin = (probability - threshold) / denominator
        return _valid_score({"probability_margin": probability_margin})

    return ShadowScore(None, {}, False, f"unknown_grid_coin:{coin}")


def trend_continuation_score(
    leg: Any,
    signal: dict[str, Any],
    *,
    price: float,
) -> ShadowScore:
    """Score how much room an active trend has before D5 exit and native stop.

    Exit distance is normalized by current ATR; stop distance is normalized by
    the initial stop distance.  Each component is clipped to [0, 1], and the
    weaker component becomes the continuation score.
    """
    px = _finite(price)
    atr = _finite(signal.get("atr"))
    entry = _finite(getattr(leg, "entry", None))
    stop = _finite(getattr(leg, "stop", None))
    side = getattr(leg, "side", None)
    if px is None or atr is None or atr <= 0 or entry is None or stop is None:
        return ShadowScore(None, {}, False, "missing_trend_score_inputs")

    initial_stop_distance = abs(entry - stop)
    if initial_stop_distance <= 0:
        return ShadowScore(None, {}, False, "invalid_trend_stop_distance")

    if side == SIDE_BUY:
        if bool(signal.get("exit_long")):
            return ShadowScore(0.0, {"exit_buffer": 0.0, "stop_buffer": 0.0}, True, "trend_exit_due")
        exit_level = _finite(signal.get("exit_donchian_long"))
        if exit_level is None:
            return ShadowScore(None, {}, False, "missing_trend_exit_level")
        exit_buffer = (px - exit_level) / atr
        stop_buffer = (px - stop) / initial_stop_distance
    elif side == SIDE_SELL:
        if bool(signal.get("exit_short")):
            return ShadowScore(0.0, {"exit_buffer": 0.0, "stop_buffer": 0.0}, True, "trend_exit_due")
        exit_level = _finite(signal.get("exit_donchian_short"))
        if exit_level is None:
            return ShadowScore(None, {}, False, "missing_trend_exit_level")
        exit_buffer = (exit_level - px) / atr
        stop_buffer = (stop - px) / initial_stop_distance
    else:
        return ShadowScore(None, {}, False, "unknown_trend_side")

    return _valid_score({"exit_buffer": exit_buffer, "stop_buffer": stop_buffer})


def shadow_preemption_decision(
    *,
    active_trend: Any,
    trend_signal: dict[str, Any],
    trend_price: float,
    candidate_coin: str,
    candidate_signal: dict[str, Any],
    hysteresis: float = DEFAULT_SHADOW_SWITCH_HYSTERESIS,
) -> dict[str, Any]:
    """Compare one fresh grid candidate with the active trend without executing it."""
    grid_score = grid_admission_score(candidate_coin, candidate_signal)
    trend_score = trend_continuation_score(active_trend, trend_signal, price=trend_price)
    band = max(0.0, float(hysteresis))

    recommendation = "observe_only"
    delta: float | None = None
    if grid_score.valid and trend_score.valid and grid_score.value is not None and trend_score.value is not None:
        delta = float(grid_score.value - trend_score.value)
        if delta > band:
            recommendation = "switch"
        elif delta < -band:
            recommendation = "hold"
        else:
            recommendation = "indeterminate"

    return {
        "score_version": SCORE_VERSION,
        "candidate_coin": str(candidate_coin).upper(),
        "candidate_score": grid_score.value,
        "candidate_components": grid_score.components,
        "candidate_score_valid": grid_score.valid,
        "candidate_score_reason": grid_score.reason,
        "active_trend_coin": getattr(active_trend, "coin", None),
        "trend_score": trend_score.value,
        "trend_components": trend_score.components,
        "trend_score_valid": trend_score.valid,
        "trend_score_reason": trend_score.reason,
        "score_delta": delta,
        "hysteresis": band,
        "recommendation": recommendation,
    }
