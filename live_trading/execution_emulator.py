"""Deterministic, network-free emulator for SoDEX execution semantics."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, Mapping

from .execution_semantics import (
    ExecutionReport,
    Fill,
    OrderStatus,
    ProtectiveStopState,
    SIDE_BUY,
    SIDE_SELL,
    SymbolRules,
    decimal_value,
    normalize_order_payload,
    protective_stop_state,
)


class AmbiguousAcknowledgement(RuntimeError):
    """The exchange accepted the order but its acknowledgement was lost."""

    def __init__(self, client_order_id: str, operation: str):
        self.client_order_id = client_order_id
        self.operation = operation
        super().__init__(f"{operation} acknowledgement lost: {client_order_id}")


class DuplicateClientOrderId(RuntimeError):
    """A submission reused an identity already known to the emulator."""


@dataclass(frozen=True)
class OrderTransition:
    status: OrderStatus
    fill_quantity: Decimal = Decimal(0)
    fill_price: Decimal = Decimal(0)

    @classmethod
    def fill(
        cls, status: OrderStatus, quantity: Any, price: Any
    ) -> "OrderTransition":
        return cls(
            status,
            decimal_value(quantity, "fill quantity"),
            decimal_value(price, "fill price"),
        )


@dataclass(frozen=True)
class ExecutionScenario:
    transitions: Mapping[str, tuple[OrderTransition, ...]] = field(default_factory=dict)
    ambiguous_market_placements: frozenset[str] = frozenset()
    ambiguous_stop_placements: frozenset[str] = frozenset()
    ambiguous_cancels: frozenset[str] = frozenset()
    cancel_visibility_lag: Mapping[str, int] = field(default_factory=dict)
    position_visibility_lag: Mapping[str, int] = field(default_factory=dict)


@dataclass
class EmulatedPosition:
    quantity: Decimal = Decimal(0)
    average_price: Decimal = Decimal(0)

    def as_dict(self) -> dict[str, float] | None:
        if self.quantity == 0:
            return None
        return {
            "quantity": float(self.quantity),
            "entry_price": float(self.average_price),
        }


@dataclass
class EmulatedOrder:
    order_id: int
    client_order_id: str
    side: int
    order_type: int
    reduce_only: bool
    report: ExecutionReport
    price: Decimal | None = None
    stop_price: Decimal | None = None
    stop_quantity: Decimal | None = None
    global_stop: bool = False
    transitions: tuple[OrderTransition, ...] = ()
    transition_index: int = 0
    cancel_visible_remaining: int = 0

    @property
    def status(self) -> OrderStatus:
        return self.report.status

    @property
    def terminal(self) -> bool:
        return self.report.terminal


class SodexExecutionEmulator:
    """Minimal exchange state machine driven only by explicit scenario steps."""

    def __init__(
        self,
        *,
        symbol: str,
        symbol_id: int,
        symbol_metadata: Mapping[str, Any],
        scenario: ExecutionScenario | None = None,
        maker_fee: float = 0.0,
        taker_fee: float = 0.0,
        funding_hourly: float = 0.0,
        fill_trace_sink: list[dict[str, Any]] | None = None,
    ) -> None:
        self.symbol = symbol
        self.symbol_id = int(symbol_id)
        self.symbol_metadata = dict(symbol_metadata)
        self.rules = SymbolRules.from_metadata(self.symbol_metadata)
        self.scenario = scenario or ExecutionScenario()
        self.orders: dict[str, EmulatedOrder] = {}
        self.trades: list[Fill] = []
        self.events: list[dict[str, Any]] = []
        self._actual_position = EmulatedPosition()
        self._visible_position = EmulatedPosition()
        self._pending_visible_position: EmulatedPosition | None = None
        self._position_visibility_remaining = 0
        self._order_sequence = 0
        self._generated_id_sequence = 0
        self._ambiguous_raised: set[tuple[str, str]] = set()
        self.maker_fee = float(maker_fee)
        self.taker_fee = float(taker_fee)
        self.funding_hourly = float(funding_hourly)
        self.current_reference_price = Decimal(0)
        self.realized_pnl = 0.0
        self.fees = 0.0
        self.funding = 0.0
        self.turnover = 0.0
        self.fill_count = 0
        self.replay_time: Any = None
        self.fill_trace: list[dict[str, Any]] = []
        self.fill_trace_sink = fill_trace_sink

    def _next_client_order_id(self) -> str:
        self._generated_id_sequence += 1
        return f"emu-{self.symbol}-{self._generated_id_sequence}"

    def normalize_order(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        return normalize_order_payload(raw, self.rules)

    def _record(self, kind: str, **details: Any) -> None:
        self.events.append({"sequence": len(self.events) + 1, "kind": kind, **details})

    def set_replay_time(self, replay_time: Any) -> None:
        self.replay_time = replay_time

    def get_fill_trace(self) -> list[dict[str, Any]]:
        if self.fill_trace_sink is not None:
            return [dict(record) for record in self.fill_trace_sink]
        return [dict(record) for record in self.fill_trace]

    def _raise_ambiguous_once(
        self,
        *,
        client_order_id: str,
        operation: str,
        configured: frozenset[str],
    ) -> None:
        key = (operation, client_order_id)
        if client_order_id in configured and key not in self._ambiguous_raised:
            self._ambiguous_raised.add(key)
            self._record(
                "ACKNOWLEDGEMENT_LOST",
                clOrdID=client_order_id,
                operation=operation,
            )
            raise AmbiguousAcknowledgement(client_order_id, operation)

    def _submit_order(
        self,
        *,
        side: int,
        order_type: int,
        quantity: Any,
        reduce_only: bool,
        client_order_id: str | None,
        stop_price: Any | None = None,
        price: Any | None = None,
        global_stop: bool = False,
    ) -> EmulatedOrder:
        identity = client_order_id or self._next_client_order_id()
        if identity in self.orders:
            existing = self.orders[identity]
            self._record(
                "DUPLICATE_SUBMISSION",
                clOrdID=identity,
                existingStatus=existing.status.value,
            )
            raise DuplicateClientOrderId(identity)
        payload: dict[str, Any] = {
            "clOrdID": identity,
            "side": side,
            "type": order_type,
            "quantity": None if global_stop else quantity,
            "reduceOnly": reduce_only,
        }
        if stop_price is not None:
            payload.update({"stopPrice": stop_price, "modifier": 2})
        elif price is not None:
            payload["price"] = price
        normalized = self.normalize_order(payload)
        requested = decimal_value(normalized.get("quantity") or 0, "quantity")
        self._order_sequence += 1
        order = EmulatedOrder(
            order_id=self._order_sequence,
            client_order_id=identity,
            side=int(side),
            order_type=int(order_type),
            reduce_only=bool(reduce_only),
            report=ExecutionReport(identity, requested),
            price=(
                decimal_value(normalized["price"], "price")
                if normalized.get("price") is not None else None
            ),
            stop_price=(
                decimal_value(normalized["stopPrice"], "stop price")
                if normalized.get("stopPrice") is not None else None
            ),
            stop_quantity=(None if global_stop else requested),
            global_stop=global_stop,
            transitions=tuple(self.scenario.transitions.get(identity, ())),
        )
        self.orders[identity] = order
        self._record("ORDER_ACCEPTED", clOrdID=identity, status=OrderStatus.NEW.value)
        return order

    def place_market_order(
        self,
        *,
        side: int,
        quantity: Any,
        client_order_id: str | None = None,
        reduce_only: bool = False,
    ) -> dict[str, Any]:
        order = self._submit_order(
            side=side,
            order_type=2,
            quantity=quantity,
            reduce_only=reduce_only,
            client_order_id=client_order_id,
        )
        identity = order.client_order_id
        self._raise_ambiguous_once(
            client_order_id=identity,
            operation="MARKET_PLACEMENT",
            configured=self.scenario.ambiguous_market_placements,
        )
        return self.order_snapshot(order)

    def place_protective_stop(
        self,
        *,
        side: int,
        stop_price: Any,
        quantity: Any | None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        order = self._submit_order(
            side=side,
            order_type=1,
            quantity=quantity or 0,
            reduce_only=True,
            client_order_id=client_order_id,
            stop_price=stop_price,
            global_stop=quantity is None,
        )
        self._raise_ambiguous_once(
            client_order_id=order.client_order_id,
            operation="PROTECTIVE_STOP_PLACEMENT",
            configured=self.scenario.ambiguous_stop_placements,
        )
        return self.order_snapshot(order)

    def place_limit_order(
        self,
        *,
        side: int,
        price: Any,
        quantity: Any,
        reduce_only: bool = False,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        order = self._submit_order(
            side=side,
            order_type=1,
            quantity=quantity,
            reduce_only=reduce_only,
            client_order_id=client_order_id,
            price=price,
        )
        return self.order_snapshot(order)

    def advance_order(
        self,
        client_order_id: str,
        transition: OrderTransition | None = None,
    ) -> dict[str, Any]:
        order = self.orders[client_order_id]
        if transition is None and order.transition_index >= len(order.transitions):
            return self.order_snapshot(order)
        if transition is None:
            transition = order.transitions[order.transition_index]
            order.transition_index += 1
        if transition.fill_quantity > 0:
            proposed = (
                transition.fill_quantity
                if order.side == SIDE_BUY else -transition.fill_quantity
            )
            effective_signed = self._effective_signed_fill(order, proposed)
            effective_quantity = abs(effective_signed)
            effective_status = transition.status
            if (
                order.reduce_only
                and transition.status == OrderStatus.FILLED
                and order.report.executed_quantity + effective_quantity
                < order.report.requested_quantity
            ):
                effective_status = OrderStatus.EXPIRED
            if effective_quantity <= 0:
                if transition.status == OrderStatus.FILLED and order.reduce_only:
                    order.report = order.report.terminate(OrderStatus.EXPIRED)
                elif transition.status.value in {
                    OrderStatus.EXPIRED.value,
                    OrderStatus.CANCELED.value,
                    OrderStatus.REJECTED.value,
                }:
                    order.report = order.report.terminate(transition.status)
                else:
                    self._record(
                        "REDUCE_ONLY_NO_FILL",
                        clOrdID=order.client_order_id,
                        status=order.status.value,
                    )
                return self.order_snapshot(order)
            order.report = order.report.apply_fill(
                effective_quantity,
                transition.fill_price,
                status=effective_status,
            )
            self.trades.append(
                Fill(
                    order.client_order_id,
                    effective_quantity,
                    transition.fill_price,
                )
            )
            self._apply_position_fill(order, effective_signed, transition.fill_price)
            self._record(
                "FILL",
                clOrdID=order.client_order_id,
                quantity=str(effective_quantity),
                price=str(transition.fill_price),
                status=effective_status.value,
            )
        elif transition.status != order.status:
            order.report = order.report.terminate(transition.status)
            self._record(
                "ORDER_TERMINAL",
                clOrdID=order.client_order_id,
                status=transition.status.value,
            )
        return self.order_snapshot(order)

    def apply_transition(self, transition: Any) -> dict[str, Any]:
        return self.advance_order(transition.client_order_id, transition)

    def advance_all(self) -> None:
        for identity in sorted(self.orders):
            self.advance_order(identity)

    def cancel_order(self, client_order_id: str) -> None:
        order = self.orders[client_order_id]
        if order.terminal:
            return
        order.report = order.report.terminate(OrderStatus.CANCELED)
        order.cancel_visible_remaining = max(
            0, int(self.scenario.cancel_visibility_lag.get(client_order_id, 0))
        )
        self._record("ORDER_CANCELED", clOrdID=client_order_id)
        self._raise_ambiguous_once(
            client_order_id=client_order_id,
            operation="CANCEL",
            configured=self.scenario.ambiguous_cancels,
        )

    def trigger_stop(self, client_order_id: str, *, fill_price: Any | None = None) -> None:
        order = self.orders[client_order_id]
        if order.stop_price is None or order.terminal:
            raise ValueError("order is not a standing protective stop")
        position_quantity = abs(self._actual_position.quantity)
        effective_quantity = (
            position_quantity
            if order.global_stop else min(order.stop_quantity or Decimal(0), position_quantity)
        )
        if effective_quantity <= 0:
            order.report = order.report.terminate(OrderStatus.EXPIRED)
            return
        if order.global_stop:
            order.report = replace(
                order.report,
                requested_quantity=effective_quantity,
            )
        price = decimal_value(fill_price or order.stop_price, "stop fill price")
        terminal_status = (
            OrderStatus.FILLED
            if effective_quantity == order.report.requested_quantity
            else OrderStatus.EXPIRED
        )
        order.report = order.report.apply_fill(
            effective_quantity, price, status=terminal_status
        )
        self.trades.append(Fill(client_order_id, effective_quantity, price))
        signed = effective_quantity if order.side == SIDE_BUY else -effective_quantity
        self._apply_position_fill(order, signed, price)
        self._record(
            "STOP_TRIGGERED",
            clOrdID=client_order_id,
            quantity=str(effective_quantity),
            global_stop=order.global_stop,
        )

    def _effective_signed_fill(
        self, order: EmulatedOrder, signed_quantity: Decimal
    ) -> Decimal:
        if not order.reduce_only:
            return signed_quantity
        position = self._actual_position.quantity
        if position > 0 and signed_quantity < 0:
            return -min(abs(signed_quantity), position)
        if position < 0 and signed_quantity > 0:
            return min(abs(signed_quantity), abs(position))
        return Decimal(0)

    def _apply_position_fill(
        self, order: EmulatedOrder, signed_quantity: Decimal, price: Decimal
    ) -> None:
        old = self._actual_position
        applied = signed_quantity
        if old.quantity and applied and (old.quantity > 0) != (applied > 0):
            closed = min(abs(old.quantity), abs(applied))
            self.realized_pnl += float(
                closed * (price - old.average_price)
                * (1 if old.quantity > 0 else -1)
            )
        self.turnover += float(abs(applied) * price)
        fee_rate = self.taker_fee if order.order_type == 2 or order.stop_price is not None else self.maker_fee
        self.fees += float(abs(applied) * price) * fee_rate
        if applied:
            self.fill_count += 1
        new_quantity = old.quantity + applied
        if new_quantity == 0:
            updated = EmulatedPosition()
        elif old.quantity == 0 or (old.quantity > 0) != (new_quantity > 0):
            updated = EmulatedPosition(new_quantity, price)
        elif (old.quantity > 0) == (applied > 0) and applied != 0:
            total = abs(old.quantity) + abs(applied)
            average = (
                old.average_price * abs(old.quantity) + price * abs(applied)
            ) / total
            updated = EmulatedPosition(new_quantity, average)
        else:
            updated = EmulatedPosition(new_quantity, old.average_price)
        self._actual_position = updated
        record = {
            "sequence": len(self.fill_trace) + 1,
            "replay_timestamp": self.replay_time,
            "coin": self.symbol,
            "clOrdID": order.client_order_id,
            "side": SIDE_BUY if applied > 0 else SIDE_SELL,
            "quantity": float(abs(applied)),
            "fill_price": float(price),
            "order_kind": (
                "stop" if order.stop_price is not None
                else "market" if order.order_type == 2 else "limit"
            ),
            "reduceOnly": bool(order.reduce_only),
            "position_before": float(old.quantity),
            "position_after": float(updated.quantity),
        }
        self.fill_trace.append(record)
        if self.fill_trace_sink is not None:
            record = dict(record)
            record["sequence"] = len(self.fill_trace_sink) + 1
            self.fill_trace_sink.append(record)
        lag = max(
            0,
            int(self.scenario.position_visibility_lag.get(order.client_order_id, 0)),
        )
        if lag:
            self._pending_visible_position = replace(updated)
            self._position_visibility_remaining = lag
        else:
            self._visible_position = replace(updated)
            self._pending_visible_position = None
            self._position_visibility_remaining = 0

    def get_open_orders(self) -> list[dict[str, Any]]:
        visible: list[dict[str, Any]] = []
        for order in sorted(self.orders.values(), key=lambda item: item.order_id):
            active = order.status in {OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED}
            delayed_cancel = (
                order.status == OrderStatus.CANCELED
                and order.cancel_visible_remaining > 0
            )
            if active or delayed_cancel:
                visible.append(self.order_snapshot(order))
            if delayed_cancel:
                order.cancel_visible_remaining -= 1
        return visible

    def get_order_history(self) -> list[dict[str, Any]]:
        return [
            self.order_snapshot(order)
            for order in sorted(self.orders.values(), key=lambda item: item.order_id)
            if order.terminal
        ]

    def recent_trades(self) -> list[dict[str, Any]]:
        return [
            {
                "clOrdID": fill.client_order_id,
                "quantity": str(fill.quantity),
                "price": str(fill.price),
            }
            for fill in self.trades
        ]

    def position_info(self) -> dict[str, float] | None:
        current = self._visible_position.as_dict()
        if self._position_visibility_remaining > 0:
            self._position_visibility_remaining -= 1
            if self._position_visibility_remaining == 0 and self._pending_visible_position:
                self._visible_position = self._pending_visible_position
                self._pending_visible_position = None
        return current

    def set_reference_price(self, price: Any) -> None:
        self.current_reference_price = decimal_value(price, "reference price")

    def accrue_funding(self) -> None:
        if self._actual_position.quantity and self.current_reference_price > 0:
            self.funding += float(
                abs(self._actual_position.quantity)
                * self.current_reference_price
                * Decimal(str(self.funding_hourly))
                / Decimal(60)
            )

    def metrics(self, initial_equity: float = 0.0) -> dict[str, float | int]:
        unrealized = float(
            self._actual_position.quantity
            * (self.current_reference_price - self._actual_position.average_price)
        )
        final = float(initial_equity) + self.realized_pnl - self.fees - self.funding + unrealized
        return {
            "initial_equity": round(float(initial_equity), 4),
            "final_equity": round(final, 4),
            "return_pct": round((final / initial_equity - 1.0) * 100, 4)
            if initial_equity else 0.0,
            "realized_pnl": round(self.realized_pnl, 4),
            "unrealized_pnl": round(unrealized, 4),
            "fees": round(self.fees, 4),
            "funding": round(self.funding, 4),
            "turnover": round(self.turnover, 4),
            "fills": self.fill_count,
        }

    def protective_stop_status(self, client_order_id: str) -> ProtectiveStopState:
        order = self.orders[client_order_id]
        standing = order.status in {OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED}
        triggered = any(
            fill.client_order_id == client_order_id for fill in self.trades
        )
        visible = self.position_info()
        return protective_stop_state(
            standing=standing,
            triggered=triggered,
            position_quantity=(visible or {}).get("quantity", 0),
        )

    @staticmethod
    def order_snapshot(order: EmulatedOrder) -> dict[str, Any]:
        return {
            "orderID": order.order_id,
            "clOrdID": order.client_order_id,
            "side": order.side,
            "type": order.order_type,
            "price": str(order.price) if order.price is not None else None,
            "size": str(order.report.requested_quantity),
            "status": order.status.value,
            "requestedQty": str(order.report.requested_quantity),
            "executedQty": str(order.report.executed_quantity),
            "executedValue": str(order.report.executed_value),
            "averagePrice": str(order.report.average_fill_price),
            "reduceOnly": order.reduce_only,
            "stopPrice": str(order.stop_price) if order.stop_price is not None else None,
            "stop_price": str(order.stop_price) if order.stop_price is not None else None,
            "modifier": 2 if order.stop_price is not None else 1,
            "globalStop": order.global_stop,
        }

    def snapshot(self) -> dict[str, Any]:
        """Stable serializable state for deterministic replay assertions."""
        return {
            "orders": [
                self.order_snapshot(order)
                for order in sorted(self.orders.values(), key=lambda item: item.order_id)
            ],
            "trades": self.recent_trades(),
            "actual_position": self._actual_position.as_dict(),
            "visible_position": self._visible_position.as_dict(),
            "events": list(self.events),
            "sequences": {
                "order": self._order_sequence,
                "generated_id": self._generated_id_sequence,
            },
        }
