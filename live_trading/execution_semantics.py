"""Pure execution semantics shared by production and deterministic emulation."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR
from enum import Enum
from typing import Any, Iterable, Mapping

# `is_definitive_rejection` lives next to the exception classes it classifies
# (`weekend_grid_bot.sodex_client`); this module must not import from there,
# because that module already imports this one.


SIDE_BUY = 1
SIDE_SELL = 2
TYPE_MARKET = 2


class SemanticsValidationError(RuntimeError):
    pass


class OrderStatus(str, Enum):
    NEW = "NEW"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


TERMINAL_ORDER_STATUSES = frozenset(
    {
        OrderStatus.FILLED.value,
        OrderStatus.CANCELED.value,
        "CANCELLED",
        OrderStatus.REJECTED.value,
        OrderStatus.EXPIRED.value,
    }
)


class ProtectiveStopState(str, Enum):
    STANDING = "STANDING"
    TRIGGERED_FLAT = "TRIGGERED_FLAT"
    TRIGGERED_POSITION_OPEN = "TRIGGERED_POSITION_OPEN"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class SymbolRules:
    tick_size: Decimal
    step_size: Decimal
    price_precision: int
    quantity_precision: int
    min_quantity: Decimal = Decimal(0)
    market_min_quantity: Decimal = Decimal(0)
    min_notional: Decimal = Decimal(0)
    reference_price: Decimal | None = None

    @classmethod
    def from_metadata(
        cls,
        metadata: Mapping[str, Any],
        *,
        reference_price: Any | None = None,
    ) -> "SymbolRules":
        # A venue that omits a precision field is not reporting a conflict, so
        # derive it from the tick/step it did send instead of rejecting the
        # metadata: `pricePrecision` absent used to mean "unit precision", which
        # made every real tickSize look like a conflict and crashed the live
        # stop-confirmation path (audit finding F03's neighbourhood).
        tick_raw = metadata.get("tickSize")
        step_raw = metadata.get("stepSize")
        price_precision = _precision_or_derived(
            metadata.get("pricePrecision"), tick_raw
        )
        quantity_precision = _precision_or_derived(
            metadata.get("quantityPrecision"), step_raw
        )
        price_unit = Decimal(1).scaleb(-price_precision)
        quantity_unit = Decimal(1).scaleb(-quantity_precision)
        tick = decimal_value(tick_raw or price_unit, "tickSize")
        step = decimal_value(step_raw or quantity_unit, "stepSize")
        if tick % price_unit:
            raise SemanticsValidationError("tickSize conflicts with pricePrecision")
        if step % quantity_unit:
            raise SemanticsValidationError("stepSize conflicts with quantityPrecision")
        resolved_reference = reference_price
        if resolved_reference is None:
            for key in ("lastTradePrice", "markPrice", "indexPrice"):
                if metadata.get(key) not in {None, "", 0, "0"}:
                    resolved_reference = metadata[key]
                    break
        return cls(
            tick_size=tick,
            step_size=step,
            price_precision=price_precision,
            quantity_precision=quantity_precision,
            min_quantity=decimal_value(metadata.get("minQuantity") or 0, "minQuantity"),
            market_min_quantity=decimal_value(
                metadata.get("marketMinQuantity") or 0, "marketMinQuantity"
            ),
            min_notional=decimal_value(metadata.get("minNotional") or 0, "minNotional"),
            reference_price=(
                decimal_value(resolved_reference, "reference price")
                if resolved_reference is not None else None
            ),
        )


@dataclass(frozen=True)
class Fill:
    client_order_id: str
    quantity: Decimal
    price: Decimal

    @property
    def value(self) -> Decimal:
        return self.quantity * self.price


@dataclass(frozen=True)
class ExecutionReport:
    client_order_id: str
    requested_quantity: Decimal
    status: OrderStatus = OrderStatus.NEW
    executed_quantity: Decimal = Decimal(0)
    executed_value: Decimal = Decimal(0)

    @property
    def average_fill_price(self) -> Decimal:
        if self.executed_quantity <= 0:
            return Decimal(0)
        return self.executed_value / self.executed_quantity

    @property
    def terminal(self) -> bool:
        return self.status.value in TERMINAL_ORDER_STATUSES

    def apply_fill(
        self,
        quantity: Any,
        price: Any,
        *,
        status: OrderStatus = OrderStatus.PARTIALLY_FILLED,
    ) -> "ExecutionReport":
        if self.terminal:
            raise SemanticsValidationError("cannot fill a terminal order")
        fill_quantity = decimal_value(quantity, "fill quantity")
        fill_price = decimal_value(price, "fill price")
        if fill_quantity <= 0 or fill_price <= 0:
            raise SemanticsValidationError("fill quantity and price must be positive")
        executed = self.executed_quantity + fill_quantity
        if executed > self.requested_quantity:
            raise SemanticsValidationError("cumulative fill exceeds requested quantity")
        if status == OrderStatus.FILLED and executed != self.requested_quantity:
            raise SemanticsValidationError("FILLED requires full requested quantity")
        return replace(
            self,
            status=status,
            executed_quantity=executed,
            executed_value=self.executed_value + fill_quantity * fill_price,
        )

    def terminate(self, status: OrderStatus) -> "ExecutionReport":
        if status.value not in TERMINAL_ORDER_STATUSES:
            raise SemanticsValidationError(f"not a terminal status: {status.value}")
        if status == OrderStatus.FILLED and self.executed_quantity != self.requested_quantity:
            raise SemanticsValidationError("FILLED requires full requested quantity")
        return replace(self, status=status)


@dataclass(frozen=True)
class EntryFill:
    client_order_id: str
    quantity: float
    average_price: float
    source: str
    terminal_status: str | None = None
    requested_quantity: float | None = None
    executed_value: float | None = None


@dataclass(frozen=True)
class ProtectiveStopConfirmation:
    state: str
    client_order_id: str

    def __bool__(self) -> bool:
        return self.state in {
            ProtectiveStopState.STANDING.value,
            ProtectiveStopState.TRIGGERED_FLAT.value,
        }


def decimal_value(value: Any, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SemanticsValidationError(f"invalid {field}: {value!r}") from exc
    if not result.is_finite():
        raise SemanticsValidationError(f"non-finite {field}: {value!r}")
    return result


def plain_decimal(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def normalize_status(value: Any) -> str:
    return str(value or "").upper().replace(" ", "_")


def is_terminal_status(value: Any) -> bool:
    return normalize_status(value) in TERMINAL_ORDER_STATUSES


def _round_increment(value: Decimal, increment: Decimal, rounding: str) -> Decimal:
    return (value / increment).to_integral_value(rounding=rounding) * increment


def _precision_or_derived(reported: Any, quantum: Any) -> int:
    """The venue's reported precision, or the one its tick/step implies."""
    if reported is not None and str(reported) != "":
        return int(reported)
    if quantum is None:
        return 0
    try:
        exponent = decimal_value(quantum, "quantum").as_tuple().exponent
    except Exception:  # noqa: BLE001 - unusable metadata keeps the old behaviour
        return 0
    return max(0, -int(exponent))


def quantity_quantum(rules: SymbolRules) -> Decimal:
    return max(rules.step_size, Decimal(1).scaleb(-rules.quantity_precision))


def quantity_covering(value: Any, rules: SymbolRules) -> float:
    """A quantity rounded *up* to the venue's step, so it still covers `value`.

    Normalization rounds quantities **down**, so a protective quantity computed
    as "position plus a buffer" can arrive at the venue smaller than the position
    it was meant to protect — and a stop that covers only part of a position is
    the failure mode this whole path exists to avoid (audit finding F03).
    """
    quantum = quantity_quantum(rules)
    if quantum <= 0:
        return float(Decimal(str(value)))
    rounded = _round_increment(Decimal(str(value)), quantum, ROUND_CEILING)
    return float(rounded)


def expected_normalized_order(
    raw: Mapping[str, Any],
    rules: SymbolRules,
) -> dict[str, float | None]:
    """The price and quantity the venue will actually hold for this intent.

    Send and confirm must share one expectation. The send boundary rounds prices
    *against* the trader (a sell's trigger up, a buy's down) and quantities down,
    so confirming against the raw intent reports a correctly placed stop as a
    protection failure (audit finding F03: stop 97.21, tick 0.05, legal send
    97.25, tolerance 0.025 -> emergency flatten of a healthy position).
    """
    normalized = normalize_order_payload(raw, rules)
    def _number(key: str) -> float | None:
        value = normalized.get(key)
        return None if value is None else float(value)

    return {
        "price": _number("price"),
        "stop_price": _number("stopPrice"),
        "quantity": _number("quantity"),
    }


def normalize_order_payload(
    raw: Mapping[str, Any],
    rules: SymbolRules,
) -> dict[str, Any]:
    """Normalize and validate one exchange-boundary order without I/O."""
    order = dict(raw)
    side = int(order.get("side") or 0)
    if side not in {SIDE_BUY, SIDE_SELL}:
        raise SemanticsValidationError(f"invalid side: {order.get('side')!r}")
    identity = str(order.get("clOrdID") or "")
    if not re.fullmatch(r"[0-9A-Za-z_-]{1,36}", identity):
        raise SemanticsValidationError(f"invalid clOrdID: {identity!r}")

    price_quantum = max(
        rules.tick_size, Decimal(1).scaleb(-rules.price_precision)
    )
    quantity_quantum = max(
        rules.step_size, Decimal(1).scaleb(-rules.quantity_precision)
    )
    price_for_notional: Decimal | None = None
    for field in ("price", "stopPrice"):
        if order.get(field) is None:
            continue
        value = decimal_value(order[field], field)
        rounding = ROUND_FLOOR if side == SIDE_BUY else ROUND_CEILING
        value = _round_increment(value, price_quantum, rounding)
        if value <= 0:
            raise SemanticsValidationError(f"{field} rounds to zero")
        order[field] = plain_decimal(value)
        if field == "price":
            price_for_notional = value

    quantity: Decimal | None = None
    if order.get("quantity") is not None:
        quantity = _round_increment(
            decimal_value(order["quantity"], "quantity"),
            quantity_quantum,
            ROUND_DOWN,
        )
        if quantity <= 0:
            raise SemanticsValidationError("quantity rounds to zero")
        required_min = max(
            rules.min_quantity,
            rules.market_min_quantity
            if int(order.get("type") or 0) == TYPE_MARKET else Decimal(0),
        )
        if required_min and quantity < required_min:
            raise SemanticsValidationError(
                f"quantity {quantity} below minimum {required_min}"
            )
        order["quantity"] = plain_decimal(quantity)

    if quantity is not None and not bool(order.get("reduceOnly")):
        if rules.min_notional:
            reference = price_for_notional or rules.reference_price
            if reference is None:
                raise SemanticsValidationError(
                    "cannot validate minNotional without a reference price"
                )
            notional = reference * quantity
            if notional < rules.min_notional:
                raise SemanticsValidationError(
                    f"notional {notional} below minimum {rules.min_notional}"
                )
    return order


def aggregate_fills(
    client_order_id: str,
    fills: Iterable[Mapping[str, Any] | Fill],
) -> tuple[Decimal, Decimal]:
    quantity = Decimal(0)
    value = Decimal(0)
    for item in fills:
        if isinstance(item, Fill):
            identity = item.client_order_id
            fill_quantity = item.quantity
            fill_price = item.price
        else:
            identity = str(item.get("clOrdID") or item.get("clientOrderId") or "")
            fill_quantity = decimal_value(item.get("quantity") or item.get("qty") or 0, "fill quantity")
            fill_price = decimal_value(item.get("price") or 0, "fill price")
        if identity != client_order_id or fill_quantity <= 0 or fill_price <= 0:
            continue
        quantity += abs(fill_quantity)
        value += abs(fill_quantity) * fill_price
    return quantity, value


def reconcile_terminal_entry(
    *,
    client_order_id: str,
    requested_quantity: Any,
    terminal_order: Mapping[str, Any] | None,
    fills: Iterable[Mapping[str, Any] | Fill],
    expected_position_sign: int,
    position_quantity: Any = 0,
    position_average_price: Any = 0,
) -> EntryFill | None:
    """Resolve final entry execution only after a terminal order is visible."""
    if not terminal_order or not is_terminal_status(terminal_order.get("status")):
        return None
    executed_raw = terminal_order.get("executed_qty")
    if executed_raw is None:
        return None
    executed = max(decimal_value(executed_raw, "executed quantity"), Decimal(0))
    requested = decimal_value(requested_quantity, "requested quantity")
    signed_position = decimal_value(position_quantity or 0, "position quantity")
    position_qty = (
        abs(signed_position)
        if signed_position * Decimal(expected_position_sign) > 0 else Decimal(0)
    )
    status = normalize_status(terminal_order.get("status"))
    if executed <= 0:
        if position_qty > 0:
            return None
        return EntryFill(
            client_order_id,
            0.0,
            0.0,
            "terminal_order",
            terminal_status=status,
            requested_quantity=float(requested),
            executed_value=0.0,
        )

    fills_quantity, fills_value = aggregate_fills(client_order_id, fills)
    executed_value = decimal_value(
        terminal_order.get("executed_value") or 0, "executed value"
    )
    order_average = decimal_value(
        terminal_order.get("average_price") or 0, "average price"
    )
    position_average = decimal_value(
        position_average_price or 0, "position average price"
    )
    final_quantity = max(executed, position_qty)
    average = Decimal(0)
    source = "terminal_order"
    if position_qty > executed and position_average > 0:
        average = position_average
        source = "terminal_order+position"
    elif executed_value > 0:
        average = executed_value / executed
    elif order_average > 0:
        average = order_average
    elif fills_quantity >= executed and fills_value > 0:
        average = fills_value / fills_quantity
        executed_value = fills_value
        source = "terminal_order+trades"
    elif position_qty >= executed and position_average > 0:
        average = position_average
        source = "terminal_order+position"
    if average <= 0:
        return None
    if executed_value <= 0:
        executed_value = executed * average
    return EntryFill(
        client_order_id,
        float(final_quantity),
        float(average),
        source,
        terminal_status=status,
        requested_quantity=float(requested),
        executed_value=float(executed_value),
    )


def protective_stop_state(*, standing: bool, triggered: bool, position_quantity: Any) -> ProtectiveStopState:
    if standing:
        return ProtectiveStopState.STANDING
    if triggered:
        quantity = abs(decimal_value(position_quantity or 0, "position quantity"))
        return (
            ProtectiveStopState.TRIGGERED_FLAT
            if quantity == 0 else ProtectiveStopState.TRIGGERED_POSITION_OPEN
        )
    return ProtectiveStopState.UNKNOWN
