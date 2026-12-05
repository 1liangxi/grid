"""Replay-facing adapter for the deterministic SoDEX emulator.

The default profile intentionally freezes the current MockExecution assumptions
(close/mid market fills, full crossed limit fills, and insertion-order bar
processing). It is opt-in and does not replace MockExecution in replay_engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Mapping

from .bar_execution_scenarios import legacy_mock_compatible_transitions
from .execution_emulator import OrderTransition, SodexExecutionEmulator
from .execution_semantics import (
    EntryFill,
    OrderStatus,
    ProtectiveStopConfirmation,
    ProtectiveStopState,
    SIDE_BUY,
    SIDE_SELL,
    reconcile_terminal_entry,
)


LEGACY_MOCK_COMPATIBLE = "legacy_mock_compatible"


def _replay_symbol_metadata(coin: str, info: Mapping[str, Any]) -> dict[str, Any]:
    supplied = info.get("execution_symbol_metadata")
    if isinstance(supplied, Mapping):
        return dict(supplied)
    # MockExecution uses whole-unit price ticks and accepts its small replay
    # quantities. The metadata below expresses those same assumptions through
    # the shared normalization core.
    return {
        "symbol": coin,
        "symbolID": 0,
        "tickSize": "1",
        "stepSize": "0.000000000000000001",
        "pricePrecision": 0,
        "quantityPrecision": 18,
        "minQuantity": "0",
        "minNotional": "0",
        "lastTradePrice": "1",
    }


def _legacy_normalization_metadata(engine_metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Keep engine-visible grid ticks while making Mock raw fractional prices identity."""
    metadata = dict(engine_metadata)
    metadata.update(
        {
            "tickSize": "0.000000000000000001",
            "stepSize": "0.000000000000000001",
            "pricePrecision": 18,
            "quantityPrecision": 18,
            "minQuantity": "0",
            "minNotional": "0",
            "lastTradePrice": "1",
        }
    )
    return metadata


class EmulatedClientFacade:
    """Small client-shaped view used by LiveEngine's existing replay calls."""

    def __init__(self, owner: "EmulatedExecution", coin: str):
        self.owner = owner
        self.coin = coin
        self.symbol_id = owner.states[coin].symbol_id

    def get_ticker(self) -> dict[str, float]:
        price = self.owner._emulators[self.coin].current_reference_price
        value = float(price)
        return {"last": value, "bid": value, "ask": value, "mid": value}

    def position_info(self, symbol_id: int) -> dict[str, float] | None:
        return self.owner._emulators[self.coin].position_info()

    def recent_trade_clord_ids(self, limit: int = 100) -> set[str]:
        return {
            trade["clOrdID"]
            for trade in self.owner._emulators[self.coin].recent_trades()[-limit:]
        }

    def get_open_orders(self) -> list[dict[str, Any]]:
        return self.owner.get_open_orders_for(self.coin)

    def cancel_order(self, symbol_id: int, order: dict[str, Any]) -> None:
        identity = str(order.get("clOrdID") or "")
        if identity:
            self.owner._emulators[self.coin].cancel_order(
                self.owner._resolve_identity(self.coin, identity)
            )

    def place_orders(self, symbol_id: int, orders: list[dict[str, Any]]) -> dict[str, Any]:
        return self.owner._place_orders(self.coin, orders)

    def place_market_order(self, **kwargs: Any) -> dict[str, Any]:
        return self.owner._place_market_order(self.coin, **kwargs)


class EmulatedExecution:
    """LiveEngine-compatible deterministic execution profile."""

    def __init__(
        self,
        config: Any,
        *,
        profile: str = LEGACY_MOCK_COMPATIBLE,
        scenarios: Mapping[str, Any] | None = None,
    ) -> None:
        if profile != LEGACY_MOCK_COMPATIBLE:
            raise ValueError(f"unsupported execution profile: {profile}")
        self.profile = profile
        self.config = config
        self.clients: dict[str, EmulatedClientFacade] = {}
        self.states: dict[str, Any] = {}
        self._emulators: dict[str, SodexExecutionEmulator] = {}
        self.fill_trace: list[dict[str, Any]] = []
        self.replay_time: Any = None
        self._order_sequences: dict[str, int] = {}
        self._market_sequences: dict[str, int] = {}
        self._identity_aliases: dict[str, dict[str, str]] = {}
        self.initial_equity = float(config.capital_total_usd or 400.0)
        fees = config.raw.get("fees", {})
        maker_fee = float(fees.get("maker", 0.0))
        taker_fee = float(fees.get("taker", 0.0))
        funding_hourly = float(fees.get("funding_baseline_hourly", 0.0))
        for index, coin in enumerate(("BTC", "ETH", "SOL")):
            info = config.symbols.get(coin, {})
            metadata = _replay_symbol_metadata(coin, info)
            metadata["symbolID"] = index + 1
            normalization_metadata = _legacy_normalization_metadata(metadata)
            normalization_metadata["symbolID"] = index + 1
            scenario = (scenarios or {}).get(coin)
            emu = SodexExecutionEmulator(
                symbol=coin,
                symbol_id=index + 1,
                symbol_metadata=normalization_metadata,
                scenario=scenario,
                maker_fee=maker_fee,
                taker_fee=taker_fee,
                funding_hourly=funding_hourly,
                fill_trace_sink=self.fill_trace,
            )
            self._emulators[coin] = emu
            self._order_sequences[coin] = 0
            self._market_sequences[coin] = 0
            self._identity_aliases[coin] = {}
            state = SimpleNamespace(
                symbol=coin,
                client=None,
                symbol_id=index + 1,
                symbol_info=metadata,
            )
            self.states[coin] = state
            self.clients[coin] = EmulatedClientFacade(self, coin)
            state.client = self.clients[coin]
        self.peak_equity = self.initial_equity
        self.max_drawdown = 0.0
        self.equity_curve: list[tuple[Any, float]] = []

    def connect(self, set_leverage: bool = False) -> None:
        return None

    def set_replay_time(self, replay_time: Any) -> None:
        self.replay_time = replay_time
        for emulator in self._emulators.values():
            emulator.set_replay_time(replay_time)

    def get_fill_trace(self) -> list[dict[str, Any]]:
        return [dict(record) for record in self.fill_trace]

    def _legacy_order_id(self, coin: str, raw: Any) -> str:
        text = str(raw or "")
        if text.startswith("livegrid-"):
            return f"livegrid-{coin}-{self._order_sequences[coin]}"
        if text.startswith("wkg-sl-"):
            return f"wkg-sl-{coin}-{self._order_sequences[coin]}"
        return text or f"mock-{coin}-{self._order_sequences[coin]}"

    def _legacy_market_id(self, coin: str, raw: Any) -> str:
        if raw:
            return str(raw)
        self._market_sequences[coin] += 1
        return f"mkt-{coin}-{self._market_sequences[coin]}"

    def _resolve_identity(self, coin: str, identity: str) -> str:
        return self._identity_aliases[coin].get(identity, identity)

    def _display_identity(self, coin: str, identity: str) -> str:
        for raw, actual in self._identity_aliases[coin].items():
            if actual == identity and raw != f"wkg-sl-{coin}":
                return raw
        return identity

    def _place_orders(self, coin: str, orders: list[dict[str, Any]]) -> dict[str, Any]:
        emu = self._emulators[coin]
        result: list[dict[str, Any]] = []
        for raw in orders:
            self._order_sequences[coin] += 1
            identity = self._legacy_order_id(coin, raw.get("clOrdID"))
            raw_identity = str(raw.get("clOrdID") or "")
            if raw_identity.startswith("wkg-sl-"):
                self._identity_aliases[coin][raw_identity] = identity
            stop = raw.get("stopPrice") is not None or int(raw.get("modifier") or 0) == 2
            if stop:
                placed = emu.place_protective_stop(
                    side=int(raw.get("side") or SIDE_SELL),
                    stop_price=raw.get("stopPrice"),
                    # MockExecution's protective stop closes the full live
                    # position at trigger time, regardless of requested qty.
                    quantity=None,
                    client_order_id=identity,
                )
            else:
                placed = emu.place_limit_order(
                    side=int(raw.get("side") or SIDE_BUY),
                    price=raw.get("price"),
                    quantity=raw.get("quantity"),
                    reduce_only=bool(raw.get("reduceOnly")),
                    client_order_id=identity,
                )
            result.append(placed)
        return {"orders": result, "count": len(result)}

    def _place_market_order(self, coin: str, **kwargs: Any) -> dict[str, Any]:
        emu = self._emulators[coin]
        identity = self._legacy_market_id(coin, kwargs.get("cl_ord_id"))
        placed = emu.place_market_order(
            side=int(kwargs["side"]),
            quantity=kwargs["quantity"],
            reduce_only=bool(kwargs.get("reduce_only")),
            client_order_id=identity,
        )
        requested = kwargs["quantity"]
        price = emu.current_reference_price
        if price > 0 and placed["status"] == OrderStatus.NEW.value:
            placed = emu.advance_order(
                identity,
                OrderTransition.fill(OrderStatus.FILLED, requested, price)
            )
        return placed

    def set_bar(self, coin: str, bar: Mapping[str, Any]) -> None:
        emu = self._emulators[coin]
        emu.set_reference_price(bar["close"])
        # MockClient.set_bar accrues funding before processing that bar's fills.
        emu.accrue_funding()
        transitions = legacy_mock_compatible_transitions(
            bar,
            emu.get_open_orders(),
            position_quantity=(emu.position_info() or {}).get("quantity", 0),
        )
        for transition in transitions:
            if emu.orders[transition.client_order_id].stop_price is not None:
                emu.trigger_stop(
                    transition.client_order_id,
                    fill_price=transition.price,
                )
            else:
                emu.advance_order(
                    transition.client_order_id,
                    OrderTransition(
                        transition.status,
                        transition.quantity,
                        transition.price,
                    ),
                )

    def available_margin(self, coin: str | None = None) -> float:
        return self.equity()

    def get_positions(self) -> dict[str, dict[str, float] | None]:
        return {coin: emu.position_info() for coin, emu in self._emulators.items()}

    def get_open_orders_for(self, coin: str) -> list[dict[str, Any]]:
        out = []
        for order in self._emulators[coin].get_open_orders():
            out.append(
                {
                    "orderID": order["orderID"],
                    "clOrdID": self._display_identity(coin, order["clOrdID"]),
                    "side": order["side"],
                    "price": float(order["price"] or 0),
                    "size": float(order["size"]),
                    "stop_price": (
                        float(order["stop_price"])
                        if order["stop_price"] is not None else None
                    ),
                    "modifier": order["modifier"],
                    "reduce_only": order["reduceOnly"],
                }
            )
        return out

    def get_open_orders(self) -> dict[str, list[dict[str, Any]]]:
        return {coin: self.get_open_orders_for(coin) for coin in self._emulators}

    def cancel_all_open_orders(self, coin: str) -> int:
        orders = self.get_open_orders_for(coin)
        for order in orders:
            self.clients[coin].cancel_order(self.states[coin].symbol_id, order)
        return len(orders)

    def cancel_and_confirm_open_orders(
        self, coin: str, *, expected_clord_ids: set[str] | None = None, **kwargs: Any
    ) -> bool:
        orders = self.get_open_orders_for(coin)
        identities = set(expected_clord_ids or set())
        identities.update(str(order["clOrdID"]) for order in orders)
        for identity in identities:
            if identity in self._emulators[coin].orders:
                self._emulators[coin].cancel_order(identity)
        return not self.get_open_orders_for(coin)

    def confirm_order_identities_absent(self, coin: str, identities: set[tuple[str, str]], **kwargs: Any) -> bool:
        active = {
            ("clOrdID", str(order["clOrdID"]))
            for order in self.get_open_orders_for(coin)
        }
        return identities.isdisjoint(active)

    def flatten_position(self, coin: str) -> bool:
        position = self.get_positions().get(coin)
        if not position:
            return True
        side = SIDE_BUY if position["quantity"] < 0 else SIDE_SELL
        self.clients[coin].place_market_order(
            symbol_id=self.states[coin].symbol_id,
            side=side,
            quantity=abs(position["quantity"]),
            reduce_only=True,
        )
        return self.get_positions().get(coin) is None

    def emergency_flatten_known(self, coin: str, entry_side: int, quantity: float) -> bool:
        side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        self.clients[coin].place_market_order(
            symbol_id=self.states[coin].symbol_id,
            side=side,
            quantity=quantity,
            reduce_only=True,
        )
        return self.get_positions().get(coin) is None

    def place_market_entry(self, coin: str, entry_side: int, requested_quantity: float, cl_ord_id: str) -> EntryFill | None:
        self.clients[coin].place_market_order(
            symbol_id=self.states[coin].symbol_id,
            side=entry_side,
            quantity=requested_quantity,
            reduce_only=False,
            cl_ord_id=cl_ord_id,
        )
        return self.reconcile_market_entry(coin, entry_side, cl_ord_id)

    def reconcile_market_entry(self, coin: str, entry_side: int, cl_ord_id: str) -> EntryFill | None:
        emu = self._emulators[coin]
        order = emu.orders.get(cl_ord_id)
        if order is None:
            return None
        terminal = emu.order_snapshot(order)
        terminal_order = {
            "clOrdID": cl_ord_id,
            "status": terminal["status"],
            "size": terminal["requestedQty"],
            "executed_qty": terminal["executedQty"],
            "executed_value": terminal["executedValue"],
            "average_price": terminal["averagePrice"],
        }
        position = emu.position_info() or {}
        return reconcile_terminal_entry(
            client_order_id=cl_ord_id,
            requested_quantity=terminal["requestedQty"],
            terminal_order=terminal_order,
            fills=emu.recent_trades(),
            expected_position_sign=1 if entry_side == SIDE_BUY else -1,
            position_quantity=position.get("quantity", 0),
            position_average_price=position.get("entry_price", 0),
        )

    def place_stop_loss(self, coin: str, stop_price: float, quantity: float | None = None, *, entry_side: int | None = None, cl_ord_id: str | None = None) -> dict[str, Any]:
        if entry_side is None:
            position = self.get_positions().get(coin) or {}
            entry_side = SIDE_SELL if position.get("quantity", 0) < 0 else SIDE_BUY
        side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        identity = cl_ord_id or f"wkg-sl-{coin}"
        return self._place_orders(
            coin,
            [{
                "clOrdID": identity,
                "modifier": 2,
                "side": side,
                "stopPrice": stop_price,
                "quantity": quantity,
                "reduceOnly": True,
            }],
        )["orders"][0]

    def confirm_protective_stop(self, coin: str, cl_ord_id: str, **kwargs: Any) -> ProtectiveStopConfirmation:
        state = self._emulators[coin].protective_stop_status(
            self._resolve_identity(coin, cl_ord_id)
        )
        return ProtectiveStopConfirmation(state.value, cl_ord_id)

    def equity(self) -> float:
        return self.initial_equity + sum(
            emu.realized_pnl - emu.fees - emu.funding
            + float(
                emu._actual_position.quantity
                * (emu.current_reference_price - emu._actual_position.average_price)
            )
            for emu in self._emulators.values()
        )

    def record_equity(self, ts: Any) -> None:
        value = self.equity()
        self.peak_equity = max(self.peak_equity, value)
        if self.peak_equity > 0:
            self.max_drawdown = min(self.max_drawdown, value / self.peak_equity - 1.0)
        self.equity_curve.append((ts, value))

    def metrics(self) -> dict[str, float | int]:
        metrics = {
            "initial_equity": round(self.initial_equity, 4),
            "final_equity": round(self.equity(), 4),
            "return_pct": round((self.equity() / self.initial_equity - 1) * 100, 4),
            "max_drawdown_pct": round(self.max_drawdown * 100, 4),
            "realized_pnl": round(sum(e.realized_pnl for e in self._emulators.values()), 4),
            "unrealized_pnl": round(sum(float(e._actual_position.quantity * (e.current_reference_price - e._actual_position.average_price)) for e in self._emulators.values()), 4),
            "fees": round(sum(e.fees for e in self._emulators.values()), 4),
            "funding": round(sum(e.funding for e in self._emulators.values()), 4),
            "turnover": round(sum(e.turnover for e in self._emulators.values()), 4),
            "fills": sum(e.fill_count for e in self._emulators.values()),
        }
        return metrics
