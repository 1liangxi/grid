"""Pure historical-bar to execution-transition mapping for replay profiles."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable, Mapping

from .execution_semantics import OrderStatus, SIDE_BUY, SIDE_SELL, decimal_value


@dataclass(frozen=True)
class BarOrderTransition:
    client_order_id: str
    status: OrderStatus
    quantity: Decimal
    price: Decimal


def legacy_mock_compatible_transitions(
    bar: Mapping[str, Any],
    open_orders: Iterable[Mapping[str, Any]],
    *,
    position_quantity: Any = 0,
) -> tuple[BarOrderTransition, ...]:
    """Freeze ``MockClient.process_limit_fills`` in a pure deterministic rule.

    Orders are traversed in the supplied open-order insertion order. The bar
    close is the reference/mid price for market orders (the adapter applies
    that rule at submission); limit buys cross when ``low <= price``, sells
    when ``high >= price``. Stops are evaluated at their stop price and use
    the full current position, matching the existing mock behavior. A stop or
    limit fill updates the local position before the next order in the same
    bar, so simultaneous events have a stable order.
    """
    high = decimal_value(bar["high"], "bar high")
    low = decimal_value(bar["low"], "bar low")
    local_position = decimal_value(position_quantity or 0, "position quantity")
    out: list[BarOrderTransition] = []
    for order in open_orders:
        identity = str(order.get("clOrdID") or "")
        side = int(order.get("side") or 0)
        if side not in {SIDE_BUY, SIDE_SELL} or not identity:
            continue
        stop_raw = order.get("stop_price")
        if stop_raw is None:
            stop_raw = order.get("stopPrice")
        if stop_raw is not None:
            stop_price = decimal_value(stop_raw, "stop price")
            triggered = (
                side == SIDE_SELL and low <= stop_price
            ) or (
                side == SIDE_BUY and high >= stop_price
            )
            if triggered:
                quantity = abs(local_position)
                out.append(
                    BarOrderTransition(
                        identity,
                        OrderStatus.FILLED if quantity > 0 else OrderStatus.EXPIRED,
                        quantity,
                        stop_price,
                    )
                )
                local_position = Decimal(0)
            continue

        price_raw = order.get("price")
        quantity_raw = order.get("size") or order.get("quantity")
        if price_raw is None or quantity_raw is None:
            continue
        price = decimal_value(price_raw, "limit price")
        quantity = abs(decimal_value(quantity_raw, "order quantity"))
        if quantity <= 0:
            continue
        if bool(order.get("reduce_only") or order.get("reduceOnly")):
            if side == SIDE_BUY and local_position < 0:
                quantity = min(quantity, abs(local_position))
            elif side == SIDE_SELL and local_position > 0:
                quantity = min(quantity, local_position)
            else:
                continue
        crossed = (
            side == SIDE_BUY and low <= price
        ) or (
            side == SIDE_SELL and high >= price
        )
        if not crossed or quantity <= 0:
            continue
        requested = abs(decimal_value(quantity_raw, "order quantity"))
        status = (
            OrderStatus.FILLED
            if quantity == requested else OrderStatus.EXPIRED
        )
        out.append(BarOrderTransition(identity, status, quantity, price))
        local_position += quantity if side == SIDE_BUY else -quantity
    return tuple(out)
