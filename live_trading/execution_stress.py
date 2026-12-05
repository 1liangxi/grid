"""Synthetic execution stress adapters for replay-only sensitivity analysis."""

from __future__ import annotations

from typing import Any

from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL

from .execution_comparison import ComparisonMockExecution
from .mock_execution import MockClient


STRESS_PROFILES: dict[str, dict[str, float]] = {
    "none": {
        "market_slippage_bps": 0.0,
        "stop_gap_bps": 0.0,
        "limit_fill_fraction": 1.0,
        "margin_haircut": 0.0,
    },
    "moderate_combined": {
        "market_slippage_bps": 5.0,
        "stop_gap_bps": 10.0,
        "limit_fill_fraction": 0.75,
        "margin_haircut": 0.10,
    },
    "severe_combined": {
        "market_slippage_bps": 15.0,
        "stop_gap_bps": 30.0,
        "limit_fill_fraction": 0.50,
        "margin_haircut": 0.20,
    },
    "market_only_severe": {
        "market_slippage_bps": 15.0,
        "stop_gap_bps": 0.0,
        "limit_fill_fraction": 1.0,
        "margin_haircut": 0.0,
    },
    "stop_gap_only_severe": {
        "market_slippage_bps": 0.0,
        "stop_gap_bps": 30.0,
        "limit_fill_fraction": 1.0,
        "margin_haircut": 0.0,
    },
    "partial_limit_only_severe": {
        "market_slippage_bps": 0.0,
        "stop_gap_bps": 0.0,
        "limit_fill_fraction": 0.50,
        "margin_haircut": 0.0,
    },
    "margin_only_severe": {
        "market_slippage_bps": 0.0,
        "stop_gap_bps": 0.0,
        "limit_fill_fraction": 1.0,
        "margin_haircut": 0.20,
    },
}


class StressMockClient(MockClient):
    def __init__(
        self,
        symbol: str,
        symbol_id: int,
        *,
        tick_size: float,
        maker_fee: float,
        taker_fee: float,
        stress_parameters: dict[str, float],
    ) -> None:
        super().__init__(
            symbol,
            symbol_id,
            tick_size=tick_size,
            maker_fee=maker_fee,
            taker_fee=taker_fee,
        )
        self.stress_parameters = stress_parameters

    def place_orders(self, symbol_id: int, orders: list[dict[str, Any]]) -> dict[str, Any]:
        result = super().place_orders(symbol_id, orders)
        for order in result["orders"]:
            order["original_size"] = float(order.get("size") or 0.0)
        return result

    def place_market_order(
        self,
        *,
        symbol_id: int,
        side: int,
        quantity: float,
        reduce_only: bool = False,
        cl_ord_id: str | None = None,
    ) -> dict[str, Any]:
        qty = float(quantity)
        if side == SIDE_SELL:
            qty = -abs(qty)
        elif side == SIDE_BUY:
            qty = abs(qty)
        if reduce_only:
            if self.position["quantity"] > 0:
                qty = -min(abs(qty), abs(self.position["quantity"]))
            elif self.position["quantity"] < 0:
                qty = min(abs(qty), abs(self.position["quantity"]))
            else:
                qty = 0.0
        if abs(qty) > 0:
            if cl_ord_id is None:
                self._market_seq += 1
                cl_ord_id = f"mkt-{self.symbol}-{self._market_seq}"
            slippage = self.stress_parameters["market_slippage_bps"] / 10000.0
            fill_price = self.current_mid * (
                1.0 + slippage if side == SIDE_BUY else 1.0 - slippage
            )
            self._apply_fill(
                qty,
                fill_price,
                cl_ord_id,
                self.taker_fee,
                order_kind="market",
                reduce_only=reduce_only,
            )
        return {"clOrdID": cl_ord_id}

    def process_limit_fills(self, bar: dict[str, float]) -> None:
        high = float(bar["high"])
        low = float(bar["low"])
        fraction = self.stress_parameters["limit_fill_fraction"]
        gap = self.stress_parameters["stop_gap_bps"] / 10000.0
        remaining: list[dict[str, Any]] = []
        for order in self.open_orders:
            side = int(order["side"])
            stop_price = order.get("stop_price")
            if stop_price is not None:
                triggered = (
                    side == SIDE_SELL and low <= float(stop_price)
                ) or (
                    side == SIDE_BUY and high >= float(stop_price)
                )
                if triggered:
                    position_quantity = float(self.position["quantity"])
                    quantity = abs(position_quantity)
                    if quantity > 0:
                        target = (
                            float(stop_price) * (1.0 - gap)
                            if side == SIDE_SELL
                            else float(stop_price) * (1.0 + gap)
                        )
                        fill_price = max(target, low) if side == SIDE_SELL else min(target, high)
                        signed = -quantity if position_quantity > 0 else quantity
                        self._apply_fill(
                            signed,
                            fill_price,
                            str(order.get("clOrdID")),
                            self.taker_fee,
                            order_kind="stop",
                            reduce_only=True,
                        )
                    continue
                remaining.append(order)
                continue

            price = float(order["price"])
            current_size = float(order.get("size") or 0.0)
            original_size = float(order.get("original_size") or current_size)
            touched = (side == SIDE_BUY and low <= price) or (side == SIDE_SELL and high >= price)
            if not touched:
                remaining.append(order)
                continue
            quantity = min(current_size, original_size * fraction)
            if order.get("reduceOnly"):
                position_quantity = float(self.position["quantity"])
                if side == SIDE_BUY and position_quantity < 0:
                    quantity = min(quantity, abs(position_quantity))
                elif side == SIDE_SELL and position_quantity > 0:
                    quantity = min(quantity, abs(position_quantity))
                else:
                    remaining.append(order)
                    continue
            if quantity <= 0:
                remaining.append(order)
                continue
            signed = quantity if side == SIDE_BUY else -quantity
            self._apply_fill(
                signed,
                price,
                str(order.get("clOrdID")),
                self.maker_fee,
                order_kind="limit",
                reduce_only=bool(order.get("reduceOnly")),
            )
            remaining_size = current_size - quantity
            if remaining_size > 1e-12:
                order["size"] = remaining_size
                remaining.append(order)
        self.open_orders = remaining


class StressComparisonMockExecution(ComparisonMockExecution):
    """ComparisonMockExecution with explicit synthetic, replay-only stress."""

    def __init__(self, config: Any, profile: str, *, funding_mode: str = "directional") -> None:
        if profile not in STRESS_PROFILES or profile == "none":
            raise ValueError(f"unsupported non-none stress profile: {profile}")
        # `funding_mode` is part of the execution contract every backend shares, and
        # the replay passes it on construction. Accepting and forwarding it keeps a
        # stress run on the same cash-flow model as the plain runs it is compared
        # with (recheck finding R6).
        super().__init__(config, funding_mode=funding_mode)
        self.stress_profile = profile
        self.stress_parameters = dict(STRESS_PROFILES[profile])
        for coin, old_client in list(self.clients.items()):
            client = StressMockClient(
                coin,
                old_client.symbol_id,
                tick_size=float(old_client.symbol_info.get("tickSize") or 1.0),
                maker_fee=old_client.maker_fee,
                taker_fee=old_client.taker_fee,
                stress_parameters=self.stress_parameters,
            )
            client.fill_trace_sink = self.fill_trace
            self.clients[coin] = client
            self.states[coin] = client

    def available_margin(self, coin: str | None = None) -> float:
        haircut = self.stress_parameters["margin_haircut"]
        return max(0.0, self.equity() * (1.0 - haircut))
