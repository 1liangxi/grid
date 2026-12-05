"""Pure risk-budget helpers shared by live and replay execution.

These functions intentionally use simple, explainable caps.  They are not a
portfolio optimizer and they do not attempt to estimate VaR.  The goal is to
prevent a small ATR or a future leverage/config change from producing an
unbounded notional position while keeping ordinary frozen-strategy sizing
unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
import math


DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE = 2.0
DEFAULT_GRID_MAX_STRESS_LOSS_PCT = 0.20
DEFAULT_LIQUIDATION_SAFETY_FRACTION = 0.5
DEFAULT_MAINTENANCE_MARGIN_RATE = 0.005


@dataclass(frozen=True)
class LiquidationGuard:
    """Whether a position's own stop can be reached before isolated-margin liquidation.

    Isolated margin liquidates when the position's loss consumes its margin, and with venue leverage `L`
    the margin is `notional / L`, so liquidation needs an adverse price move of about `1 / L` (less a
    maintenance-margin allowance). A stop farther than that never fires: the exchange closes the position
    first. `loss_at_stop_over_margin` is the expected loss at the stop divided by the margin, so the
    position is acceptable exactly when that ratio is at or below `safety_fraction`.

    `inventory_fraction` is 1.0 for a position that enters at full size (the trend leg) and the built
    fraction of the grid's notional (`lock_levels / levels`) for a grid, whose average entry therefore
    sits above the trigger and loses less than the full notional at the stop.
    """

    venue_leverage: float
    liquidation_move_pct: float
    stop_move_pct: float
    inventory_fraction: float
    loss_at_stop_over_margin: float
    safety_fraction: float
    allowed: bool
    reason: str | None


def liquidation_guard(
    *,
    venue_leverage: float,
    stop_move_pct: float,
    inventory_fraction: float = 1.0,
    safety_fraction: float = DEFAULT_LIQUIDATION_SAFETY_FRACTION,
    maintenance_margin_rate: float = DEFAULT_MAINTENANCE_MARGIN_RATE,
) -> LiquidationGuard:
    """Decide whether the stop is inside the liquidation distance, with a safety margin.

    Fail closed on unusable inputs: a leverage or stop that cannot be interpreted raises rather than
    returning "allowed", because the failure mode this guards against loses the account.
    """
    venue_leverage = _positive("venue_leverage", venue_leverage)
    safety_fraction = _positive("safety_fraction", safety_fraction)
    stop_move_pct = float(stop_move_pct)
    inventory_fraction = float(inventory_fraction)
    maintenance_margin_rate = float(maintenance_margin_rate)
    if not math.isfinite(stop_move_pct) or stop_move_pct < 0:
        raise ValueError("stop_move_pct must be finite and >= 0")
    if not math.isfinite(inventory_fraction) or not 0 < inventory_fraction <= 1:
        raise ValueError("inventory_fraction must be finite and in (0, 1]")
    if not math.isfinite(maintenance_margin_rate) or not 0 <= maintenance_margin_rate < 1:
        raise ValueError("maintenance_margin_rate must be finite and in [0, 1)")

    # Margin, as a fraction of notional, is 1/L; maintenance margin consumes part of it.
    margin_fraction = 1.0 / venue_leverage - maintenance_margin_rate
    if margin_fraction <= 0:
        return LiquidationGuard(
            venue_leverage=venue_leverage,
            liquidation_move_pct=0.0,
            stop_move_pct=stop_move_pct,
            inventory_fraction=inventory_fraction,
            loss_at_stop_over_margin=float("inf"),
            safety_fraction=safety_fraction,
            allowed=False,
            reason="maintenance_margin_exceeds_initial_margin",
        )
    loss_fraction = inventory_fraction * stop_move_pct
    ratio = loss_fraction / margin_fraction
    allowed = ratio <= safety_fraction
    return LiquidationGuard(
        venue_leverage=venue_leverage,
        liquidation_move_pct=margin_fraction,
        stop_move_pct=stop_move_pct,
        inventory_fraction=inventory_fraction,
        loss_at_stop_over_margin=ratio,
        safety_fraction=safety_fraction,
        allowed=allowed,
        reason=None
        if allowed
        else (
            f"stop at {stop_move_pct:.4f} of price with inventory {inventory_fraction:.2f} would lose "
            f"{ratio:.2f} of the position's margin at {venue_leverage:g}x, above the "
            f"{safety_fraction:.2f} limit"
        ),
    )


@dataclass(frozen=True)
class TrendRiskBudget:
    qty: float
    requested_qty: float
    notional: float
    requested_notional: float
    risk_usd: float
    requested_risk_usd: float
    effective_leverage: float
    stop_distance: float
    capped: bool
    cap_reason: str | None


@dataclass(frozen=True)
class GridRiskBudget:
    notional: float
    requested_notional: float
    effective_leverage: float
    estimated_stress_loss_usd: float
    estimated_stress_loss_pct: float
    inventory_fraction: float
    adverse_move_pct: float
    capped: bool
    cap_reason: str | None


def _positive(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and > 0")
    return value


def trend_position_budget(
    *,
    equity: float,
    entry: float,
    atr: float,
    risk_pct: float,
    stop_atr_mult: float,
    max_effective_leverage: float = DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE,
    max_notional_usd: float | None = None,
) -> TrendRiskBudget:
    """Size an ATR-risk trend position with hard notional/leverage caps."""
    equity = _positive("equity", equity)
    entry = _positive("entry", entry)
    atr = _positive("atr", atr)
    risk_pct = _positive("risk_pct", risk_pct)
    stop_atr_mult = _positive("stop_atr_mult", stop_atr_mult)
    max_effective_leverage = _positive(
        "max_effective_leverage", max_effective_leverage
    )

    stop_distance = atr * stop_atr_mult
    requested_risk_usd = equity * risk_pct
    requested_qty = requested_risk_usd / stop_distance
    requested_notional = requested_qty * entry

    caps: list[tuple[str, float]] = [
        ("max_effective_leverage", equity * max_effective_leverage)
    ]
    if max_notional_usd is not None:
        max_notional_usd = _positive("max_notional_usd", max_notional_usd)
        caps.append(("max_notional_usd", max_notional_usd))

    cap_reason, hard_cap = min(caps, key=lambda item: item[1])
    notional = min(requested_notional, hard_cap)
    capped = notional + 1e-12 < requested_notional
    qty = notional / entry
    risk_usd = qty * stop_distance
    return TrendRiskBudget(
        qty=qty,
        requested_qty=requested_qty,
        notional=notional,
        requested_notional=requested_notional,
        risk_usd=risk_usd,
        requested_risk_usd=requested_risk_usd,
        effective_leverage=notional / equity,
        stop_distance=stop_distance,
        capped=capped,
        cap_reason=cap_reason if capped else None,
    )


def grid_position_budget(
    *,
    equity: float,
    requested_notional: float,
    width: float,
    levels: int,
    lock_levels: int,
    disaster_stop: float,
    max_stress_loss_pct: float = DEFAULT_GRID_MAX_STRESS_LOSS_PCT,
) -> GridRiskBudget:
    """Cap grid notional using a conservative directional stress proxy.

    The proxy assumes directional inventory can grow to roughly
    ``lock_levels / levels`` of total grid notional (or 100% when lockdown is
    disabled), then marks that inventory from the anchor to the farther
    disaster-stop boundary.  It deliberately ignores favorable grid PnL and is
    therefore a guardrail rather than an expected-loss model.
    """
    equity = _positive("equity", equity)
    requested_notional = _positive("requested_notional", requested_notional)
    width = float(width)
    disaster_stop = float(disaster_stop)
    max_stress_loss_pct = _positive("max_stress_loss_pct", max_stress_loss_pct)
    if not math.isfinite(width) or width <= 0 or width >= 1:
        raise ValueError("width must be finite and between 0 and 1")
    if not math.isfinite(disaster_stop) or disaster_stop < 0 or disaster_stop >= 1:
        raise ValueError("disaster_stop must be finite and in [0, 1)")
    levels = int(levels)
    lock_levels = int(lock_levels)
    if levels <= 0:
        raise ValueError("levels must be > 0")

    inventory_fraction = (
        1.0
        if lock_levels <= 0
        else min(1.0, max(1.0 / levels, lock_levels / levels))
    )
    half_width = width / 2.0
    downside = 1.0 - (1.0 - half_width) * (1.0 - disaster_stop)
    upside = (1.0 + half_width) * (1.0 + disaster_stop) - 1.0
    adverse_move_pct = max(downside, upside)
    stress_per_notional = inventory_fraction * adverse_move_pct
    if stress_per_notional <= 0:
        hard_cap = requested_notional
    else:
        hard_cap = equity * max_stress_loss_pct / stress_per_notional

    notional = min(requested_notional, hard_cap)
    capped = notional + 1e-12 < requested_notional
    estimated_stress_loss_usd = notional * stress_per_notional
    return GridRiskBudget(
        notional=notional,
        requested_notional=requested_notional,
        effective_leverage=notional / equity,
        estimated_stress_loss_usd=estimated_stress_loss_usd,
        estimated_stress_loss_pct=estimated_stress_loss_usd / equity,
        inventory_fraction=inventory_fraction,
        adverse_move_pct=adverse_move_pct,
        capped=capped,
        cap_reason="max_grid_stress_loss" if capped else None,
    )
