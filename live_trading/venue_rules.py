"""Read-only venue rules: what an account must hold to trade this configuration.

The grid splits its notional across levels, so the constraint that actually sizes
a live account is *per level*, not in total:

    capital x leverage / levels  >=  minNotional      (and the size in base units
                                                       must clear minQuantity)

`minNotional` and `minQuantity` are venue-reported and validated on every write
(`execution_semantics.py`); the repository deliberately hard-codes no value. This
module turns the venue's own numbers into the one answer the operator needs
before a supervised run: how much capital this configuration requires **at the
leverage it is configured with**.

Two things it deliberately does not do: it never places an order, and it never
suggests raising leverage. Required capital falls as leverage rises, which is
exactly why "it does not fit" must not be answered with leverage — §35 measured
that raising leverage loads the grid leg, the leg that carries the drawdown.

It also reports the smallest position the venue will let us close with a market
order. The flatten and stop paths use reduce-only *market* orders, so a
per-level size below `marketMinQuantity` would accumulate inventory that cannot
be flattened in one order — a sizing problem that only appears under stress, and
therefore worth printing up front.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


DEFAULT_GRID_LEVELS = 10
_PRICE_KEYS = ("lastTradePrice", "markPrice", "indexPrice", "price", "last", "mid")


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _reference_price(symbol_info: dict[str, Any], provided: float | None) -> float | None:
    candidate = _positive(provided)
    if candidate is not None:
        return candidate
    for key in _PRICE_KEYS:
        candidate = _positive(symbol_info.get(key))
        if candidate is not None:
            return candidate
    return None


@dataclass(frozen=True)
class CoinRequirement:
    coin: str
    symbol: str
    levels: int
    min_notional: float
    min_quantity: float
    market_min_quantity: float
    step_size: float
    tick_size: float
    reference_price: float | None
    per_level_notional: float
    per_level_quantity: float | None
    required_capital_usd: float | None
    required_capital_at_leverage_1: float | None
    sufficient: bool
    binding: str
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "coin": self.coin,
            "symbol": self.symbol,
            "levels": self.levels,
            "min_notional": self.min_notional,
            "min_quantity": self.min_quantity,
            "market_min_quantity": self.market_min_quantity,
            "step_size": self.step_size,
            "tick_size": self.tick_size,
            "reference_price": self.reference_price,
            "per_level_notional": self.per_level_notional,
            "per_level_quantity": self.per_level_quantity,
            "required_capital_usd": self.required_capital_usd,
            "required_capital_at_leverage_1": self.required_capital_at_leverage_1,
            "sufficient": self.sufficient,
            "binding": self.binding,
            "warnings": list(self.warnings),
        }


def coin_requirement(
    coin: str,
    section: dict[str, Any],
    symbol_info: dict[str, Any],
    *,
    capital_usd: float,
    leverage: float,
    reference_price: float | None = None,
    venue_metadata_known: bool = True,
) -> CoinRequirement:
    """What this coin's grid requires per level, and whether capital clears it.

    `venue_metadata_known=False` means the venue was never read, which is
    reported as *not sufficient* rather than as "no minimums, therefore fine":
    a check that could not be made must not look like a check that passed.
    """
    grid = section.get("grid") if isinstance(section, dict) else None
    grid = grid if isinstance(grid, dict) else {}
    levels = int(grid.get("levels") or DEFAULT_GRID_LEVELS)
    levels = max(1, levels)
    price = _reference_price(symbol_info or {}, reference_price)

    min_notional = _positive((symbol_info or {}).get("minNotional")) or 0.0
    min_quantity = _positive((symbol_info or {}).get("minQuantity")) or 0.0
    market_min_quantity = _positive((symbol_info or {}).get("marketMinQuantity")) or 0.0
    step_size = _positive((symbol_info or {}).get("stepSize")) or 0.0
    tick_size = _positive((symbol_info or {}).get("tickSize")) or 0.0

    per_level_notional = capital_usd * leverage / levels
    per_level_quantity = (
        per_level_notional / price if price is not None and price > 0 else None
    )

    required_notional_capital = (
        min_notional * levels / leverage if min_notional > 0 else 0.0
    )
    required_quantity_capital = (
        min_quantity * price * levels / leverage
        if min_quantity > 0 and price is not None
        else 0.0
    )
    required_capital = max(required_notional_capital, required_quantity_capital) or None
    minimum_size_unverifiable = price is None and (min_quantity > 0 or market_min_quantity > 0)
    if minimum_size_unverifiable or (required_quantity_capital <= 0 and min_notional <= 0):
        binding = "unverifiable"
    elif required_notional_capital >= required_quantity_capital and min_notional > 0:
        binding = "min_notional"
    elif required_quantity_capital > 0:
        binding = "min_quantity"
    else:
        binding = "none"

    warnings: list[str] = []
    if price is None:
        warnings.append(
            "no reference price in the venue metadata, so size-based minimums "
            "are not checked; pass a ticker price to complete the check"
        )
    floor = max(min_quantity, market_min_quantity)
    if per_level_quantity is not None and floor > 0 and per_level_quantity < floor:
        warnings.append(
            f"a grid level is {per_level_quantity:.8f} base units, below the "
            f"{floor:.8f} the venue requires to place or close an order: the "
            f"position could not be flattened in one market order"
        )
    if leverage > 1 and required_capital is not None:
        warnings.append(
            f"required capital is computed at leverage {leverage:g}; at leverage 1 "
            f"it would be {min_notional * levels:.2f} USDT. Raising leverage to fit "
            f"a smaller account loads the grid leg, which carries the drawdown"
        )

    sufficient = True
    if not venue_metadata_known:
        sufficient = False
        warnings.append(
            "the venue's order rules were never read, so this check could not be "
            "made; it is reported as insufficient rather than assumed to pass"
        )
    elif price is None and (min_quantity > 0 or market_min_quantity > 0):
        # F12 of the pre-live audit: an unknown price used to make the size
        # requirement zero, so the check "passed" without checking anything. A
        # quantity floor is a *size* floor -- 0.001 BTC is 60 USDT at 60,000 and
        # 6 USDT at 6,000 -- so it cannot be evaluated without a price.
        sufficient = False
        warnings.append(
            "the venue states a minimum quantity but no reference price was "
            "available, so the size requirement could not be evaluated; this is "
            "reported as insufficient rather than assumed to pass"
        )
    elif required_capital is not None and capital_usd + 1e-9 < required_capital:
        sufficient = False

    return CoinRequirement(
        coin=coin,
        symbol=str(section.get("sodex_symbol") or coin),
        levels=levels,
        min_notional=min_notional,
        min_quantity=min_quantity,
        market_min_quantity=market_min_quantity,
        step_size=step_size,
        tick_size=tick_size,
        reference_price=price,
        per_level_notional=per_level_notional,
        per_level_quantity=per_level_quantity,
        required_capital_usd=required_capital,
        required_capital_at_leverage_1=(
            max(min_notional * levels, (min_quantity * price * levels) if min_quantity and price else 0.0)
            or None
        ),
        sufficient=sufficient,
        binding=binding,
        warnings=warnings,
    )


def symbol_rules_report(
    config: Any,
    execution: Any = None,
    *,
    reference_prices: dict[str, float] | None = None,
    enabled_only: bool = False,
) -> dict[str, Any]:
    """Per-coin venue minimums and the capital this configuration requires.

    `execution` may be anything exposing `states[coin].symbol_info` — the
    connected `SodexExecutionLayer` in production, a fake in tests. When it is
    absent the venue numbers are missing and each coin reports `sufficient:
    False` with a warning, because guessing a minimum is worse than saying the
    check could not be made.
    """
    raw = getattr(config, "raw", {}) or {}
    capital_usd = _positive((raw.get("capital") or {}).get("initial_total_usd")) or 0.0
    leverage = _positive(raw.get("leverage")) or 1.0
    symbols = raw.get("symbols") or {}
    reference_prices = reference_prices or {}

    coins: list[CoinRequirement] = []
    for coin, section in symbols.items():
        if not isinstance(section, dict):
            continue
        grid = section.get("grid") if isinstance(section.get("grid"), dict) else {}
        if enabled_only and grid.get("enabled") is False:
            continue
        symbol_info: dict[str, Any] = {}
        if execution is not None:
            state = getattr(execution, "states", {}).get(coin)
            symbol_info = dict(getattr(state, "symbol_info", None) or {})
        requirement = coin_requirement(
            coin,
            section,
            symbol_info,
            capital_usd=capital_usd,
            leverage=leverage,
            reference_price=reference_prices.get(coin),
            venue_metadata_known=bool(symbol_info),
        )
        if not symbol_info:
            requirement.warnings.append(
                "no venue metadata for this symbol: connect first, or the minimum "
                "order rules are unknown"
            )
        coins.append(requirement)

    return {
        "capital_usd": capital_usd,
        "leverage": leverage,
        "coins": [requirement.as_dict() for requirement in coins],
        "sufficient": bool(coins) and all(coin.sufficient for coin in coins),
    }
