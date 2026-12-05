"""Opt-in MockExecution vs emulator structural/accounting comparison tools."""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import date, datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .emulated_execution import EmulatedExecution
from .execution_semantics import (
    EntryFill,
    OrderStatus,
    ProtectiveStopConfirmation,
    ProtectiveStopState,
)
from .mock_execution import MockExecution
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


def _canonical_generated_id(coin: str, value: Any) -> str:
    identity = str(value or "")
    if identity.startswith("trend-entry-"):
        return f"trend-entry-{coin}"
    if identity.startswith("wkg-sl-") and identity != f"wkg-sl-{coin}":
        return f"wkg-sl-{coin}"
    return identity


@dataclass(frozen=True)
class ExecutionTrace:
    strategy_events: tuple[str, ...]
    fills: tuple[Mapping[str, Any], ...]
    open_orders: tuple[str, ...]
    final_positions: Mapping[str, Any]
    accounting: Mapping[str, Any]


class ComparisonMockExecution(MockExecution):
    """MockClient semantics with only the lifecycle methods required by LiveEngine.

    This shim is the default CLI replay profile because current LiveEngine trend
    lifecycle requires these methods. Plain MockExecution remains available through
    the explicit `default_mock` diagnostic profile.
    """

    def __init__(self, config: Any, *, funding_mode: str = "directional"):
        super().__init__(config, funding_mode=funding_mode)
        self._stop_aliases: dict[str, dict[str, str]] = {coin: {} for coin in self.clients}

    def _resolve_stop(self, coin: str, identity: str) -> str:
        return self._stop_aliases[coin].get(identity, identity)

    def _display_stop(self, coin: str, identity: str) -> str:
        for raw, actual in self._stop_aliases[coin].items():
            if actual == identity:
                return raw
        return identity

    def get_open_orders_for(self, coin: str) -> list[dict[str, Any]]:
        rows = super().get_open_orders_for(coin)
        for row in rows:
            if str(row.get("clOrdID") or "").startswith("wkg-sl-"):
                row["clOrdID"] = self._display_stop(coin, str(row["clOrdID"]))
        return rows

    def place_market_entry(self, coin: str, entry_side: int, requested_quantity: float, cl_ord_id: str) -> EntryFill | None:
        client = self.clients[coin]
        client.place_market_order(
            symbol_id=client.symbol_id,
            side=entry_side,
            quantity=requested_quantity,
            reduce_only=False,
            cl_ord_id=cl_ord_id,
        )
        position = client.position_info(client.symbol_id)
        if not position:
            return None
        return EntryFill(
            cl_ord_id,
            abs(float(position["quantity"])),
            float(position["entry_price"]),
            "mock",
            terminal_status=OrderStatus.FILLED.value,
            requested_quantity=requested_quantity,
        )

    def reconcile_market_entry(self, coin: str, entry_side: int, cl_ord_id: str) -> EntryFill | None:
        client = self.clients[coin]
        position = client.position_info(client.symbol_id)
        if not position:
            return None
        expected_sign = 1 if entry_side == SIDE_BUY else -1
        if float(position["quantity"]) * expected_sign <= 0:
            return None
        return EntryFill(
            cl_ord_id,
            abs(float(position["quantity"])),
            float(position["entry_price"]),
            "mock",
            terminal_status=OrderStatus.FILLED.value,
        )

    def place_stop_loss(self, coin: str, stop_price: float, quantity: float | None = None, *, entry_side: int | None = None, cl_ord_id: str | None = None) -> dict[str, Any]:
        client = self.clients[coin]
        position = client.position_info(client.symbol_id) or {}
        if entry_side is None:
            entry_side = SIDE_SELL if float(position.get("quantity") or 0.0) < 0 else SIDE_BUY
        identity = cl_ord_id or f"wkg-sl-{coin}"
        result = client.place_orders(
            client.symbol_id,
            [{
                "clOrdID": identity,
                "modifier": 2,
                "side": SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY,
                "type": 1,
                "timeInForce": 1,
                "stopPrice": stop_price,
                "quantity": quantity or 0.0,
                "reduceOnly": True,
            }],
        )
        actual = str(result["orders"][0]["clOrdID"])
        self._stop_aliases[coin][identity] = actual
        client.open_orders[-1]["stop_price"] = float(stop_price)
        return result

    def confirm_protective_stop(self, coin: str, cl_ord_id: str, **kwargs: Any) -> ProtectiveStopConfirmation:
        actual = self._resolve_stop(coin, cl_ord_id)
        client = self.clients[coin]
        if any(str(order.get("clOrdID")) == actual for order in client.open_orders):
            return ProtectiveStopConfirmation(ProtectiveStopState.STANDING.value, cl_ord_id)
        if actual in client.filled_clord_ids and client.position_info(client.symbol_id) is None:
            return ProtectiveStopConfirmation(ProtectiveStopState.TRIGGERED_FLAT.value, cl_ord_id)
        return ProtectiveStopConfirmation(ProtectiveStopState.UNKNOWN.value, cl_ord_id)

    def emergency_flatten_known(self, coin: str, entry_side: int, quantity: float) -> bool:
        client = self.clients[coin]
        side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        client.place_market_order(
            symbol_id=client.symbol_id, side=side, quantity=quantity, reduce_only=True,
            cl_ord_id=f"flatten-{coin}",
        )
        return client.position_info(client.symbol_id) is None


def _fill_trace(execution: Any, coin: str) -> tuple[Mapping[str, Any], ...]:
    trace = getattr(execution, "get_fill_trace", None)
    if trace is not None:
        return tuple(
            {
                **record,
                "clOrdID": _canonical_generated_id(coin, record.get("clOrdID")),
                "quantity": round(float(record.get("quantity") or 0.0), 12),
                "fill_price": round(float(record.get("fill_price") or 0.0), 12),
                "position_before": round(float(record.get("position_before") or 0.0), 12),
                "position_after": round(float(record.get("position_after") or 0.0), 12),
            }
            for record in trace()
        )
    client = execution.clients[coin]
    if hasattr(client, "fill_sequence"):
        return tuple(
            {"clOrdID": str(value), "coin": coin}
            for value in client.fill_sequence
        )
    if hasattr(client, "filled_clord_ids"):
        return tuple({"clOrdID": str(value), "coin": coin} for value in sorted(client.filled_clord_ids))
    emulator = execution._emulators[coin]
    return tuple({"clOrdID": str(fill.client_order_id), "coin": coin} for fill in emulator.trades)


def _trace(execution: Any, strategy_events: list[str]) -> ExecutionTrace:
    open_orders = tuple(
        _canonical_generated_id("ETH", order.get("clOrdID"))
        for order in execution.get_open_orders_for("ETH")
    )
    positions = execution.get_positions()
    normalized_positions = {
        coin: (
            None
            if position is None else
            {
                "quantity": round(float(position.get("quantity") or 0.0), 12),
                "entry_price": round(float(position.get("entry_price") or 0.0), 12),
            }
        )
        for coin, position in positions.items()
    }
    return ExecutionTrace(
        strategy_events=tuple(strategy_events),
        fills=_fill_trace(execution, "ETH"),
        open_orders=open_orders,
        final_positions=normalized_positions,
        accounting=execution.metrics(),
    )


def run_legacy_parity_fixture(execution: Any) -> ExecutionTrace:
    """Small fixture exercising market, crossed limit, and protective-stop fills."""
    events: list[str] = []
    execution.set_bar("ETH", {"open": 100, "high": 100, "low": 100, "close": 100})
    execution.clients["ETH"].place_market_order(
        symbol_id=execution.states["ETH"].symbol_id,
        side=SIDE_BUY,
        quantity=1.0,
        cl_ord_id="entry-1",
    )
    events.append("trend_start:ETH:long")
    execution.clients["ETH"].place_orders(
        execution.states["ETH"].symbol_id,
        [{
            "clOrdID": "grid-sell",
            "side": SIDE_SELL,
            "type": 1,
            "timeInForce": 1,
            "price": "101",
            "quantity": "1",
            "reduceOnly": False,
        }],
    )
    execution.set_bar("ETH", {"open": 100, "high": 102, "low": 100, "close": 101})
    events.append("grid_fill:ETH:sell")
    execution.clients["ETH"].place_market_order(
        symbol_id=execution.states["ETH"].symbol_id,
        side=SIDE_BUY,
        quantity=1.0,
        cl_ord_id="entry-2",
    )
    try:
        execution.place_stop_loss(
            "ETH", 95.0, quantity=1.0, entry_side=SIDE_BUY, cl_ord_id="wkg-sl-ETH"
        )
    except TypeError:
        # MockExecution's legacy helper derives the side/identity internally.
        execution.place_stop_loss("ETH", 95.0, quantity=1.0)
    events.append("stop_sent:ETH")
    execution.set_bar("ETH", {"open": 100, "high": 100, "low": 94, "close": 95})
    events.append("stop_trigger:ETH")
    execution.record_equity("fixture-end")
    return _trace(execution, events)


def _diff_values(left: Any, right: Any, label: str) -> list[dict[str, Any]]:
    return [] if left == right else [{"field": label, "left": left, "right": right}]


def compare_traces(left: ExecutionTrace, right: ExecutionTrace) -> dict[str, Any]:
    structural_differences: list[dict[str, Any]] = []
    structural_differences += _diff_values(
        left.strategy_events, right.strategy_events, "strategy_events"
    )
    structural_differences += _diff_values(left.fills, right.fills, "fills")
    structural_differences += _diff_values(
        left.open_orders, right.open_orders, "open_orders"
    )
    structural_differences += _diff_values(
        left.final_positions, right.final_positions, "final_positions"
    )
    accounting_differences: list[dict[str, Any]] = []
    for key in sorted(set(left.accounting) | set(right.accounting)):
        accounting_differences += _diff_values(
            left.accounting.get(key), right.accounting.get(key), f"accounting.{key}"
        )
    first_fill_divergence = None
    for index in range(max(len(left.fills), len(right.fills))):
        left_fill = left.fills[index] if index < len(left.fills) else None
        right_fill = right.fills[index] if index < len(right.fills) else None
        if left_fill != right_fill:
            reference = left_fill or right_fill or {}
            first_fill_divergence = {
                "index": index,
                "replay_timestamp": reference.get("replay_timestamp"),
                "left": left_fill,
                "right": right_fill,
            }
            break
    return {
        "structural": {
            "divergence_count": len(structural_differences),
            "differences": structural_differences,
        },
        "accounting": {
            "divergence_count": len(accounting_differences),
            "differences": accounting_differences,
        },
        "divergence_count": len(structural_differences) + len(accounting_differences),
        "first_fill_divergence": first_fill_divergence,
    }


def compare_legacy_profiles(config: Any) -> dict[str, Any]:
    mock = MockExecution(config)
    emulator = EmulatedExecution(config, profile="legacy_mock_compatible")
    mock_trace = run_legacy_parity_fixture(mock)
    emulator_trace = run_legacy_parity_fixture(emulator)
    return {
        "profile": "legacy_mock_compatible",
        "mock": mock_trace,
        "emulator": emulator_trace,
        **compare_traces(mock_trace, emulator_trace),
    }


def _report_trace(report: Mapping[str, Any]) -> ExecutionTrace:
    events: list[str] = []
    for event in report.get("events", []):
        kind = str(event.get("type") or "")
        if kind not in {"grid_start", "grid_stop", "trend_start", "trend_stop"}:
            continue
        events.append(
            ":".join(
                [
                    str(event.get("time") or ""),
                    kind,
                    str(event.get("coin") or ""),
                    str(event.get("side") or event.get("reason") or ""),
                ]
            )
        )
    final_orders = report.get("final_open_orders") or {}
    open_order_ids = tuple(
        sorted(
            _canonical_generated_id("ETH", order.get("clOrdID"))
            for orders in final_orders.values()
            for order in orders
        )
    )
    raw_positions = report.get("final_positions") or {}
    positions = {
        coin: (
            None if position is None else {
                "quantity": round(float(position.get("quantity") or 0.0), 12),
                "entry_price": round(float(position.get("entry_price") or 0.0), 12),
            }
        )
        for coin, position in raw_positions.items()
    }
    return ExecutionTrace(
        strategy_events=tuple(events),
        fills=tuple(
            {
                **record,
                "clOrdID": _canonical_generated_id(
                    str(record.get("coin") or ""), record.get("clOrdID")
                ),
                "quantity": round(float(record.get("quantity") or 0.0), 12),
                "fill_price": round(float(record.get("fill_price") or 0.0), 12),
                "position_before": round(float(record.get("position_before") or 0.0), 12),
                "position_after": round(float(record.get("position_after") or 0.0), 12),
            }
            for record in (report.get("fill_trace") or [])
        ),
        open_orders=open_order_ids,
        final_positions=positions,
        accounting=report.get("performance") or {},
    )


def _run_historical_report(
    factory: Any,
    *,
    start: str,
    end: str,
    report_path: Path,
) -> dict[str, Any]:
    from . import replay_engine

    original_factory = replay_engine.EXECUTION_FACTORY
    original_override = replay_engine.REPORT_PATH_OVERRIDE
    original_include_trace = replay_engine.INCLUDE_FILL_TRACE
    original_argv = sys.argv
    replay_engine.EXECUTION_FACTORY = factory
    replay_engine.REPORT_PATH_OVERRIDE = str(report_path)
    replay_engine.INCLUDE_FILL_TRACE = True
    sys.argv = ["execution_comparison", "--start", start, "--end", end]
    try:
        replay_engine.main()
        return json.loads(report_path.read_text(encoding="utf-8"))
    finally:
        replay_engine.EXECUTION_FACTORY = original_factory
        replay_engine.REPORT_PATH_OVERRIDE = original_override
        replay_engine.INCLUDE_FILL_TRACE = original_include_trace
        sys.argv = original_argv


def compare_historical_profiles(*, start: str, end: str) -> dict[str, Any]:
    """Run both adapters through the existing replay runner without its default output path."""
    with tempfile.TemporaryDirectory(prefix="execution-compare-") as temp_dir:
        temp = Path(temp_dir)
        mock_report = _run_historical_report(
            ComparisonMockExecution, start=start, end=end, report_path=temp / "mock.json"
        )
        emulator_report = _run_historical_report(
            EmulatedExecution, start=start, end=end, report_path=temp / "emulator.json"
        )
    mock_trace = _report_trace(mock_report)
    emulator_trace = _report_trace(emulator_report)
    return {
        "mode": "historical",
        "start": start,
        "end": end,
        "mock": mock_trace,
        "emulator": emulator_trace,
        **compare_traces(mock_trace, emulator_trace),
    }


def write_comparison(result: Mapping[str, Any], path: str | Path) -> None:
    def encode(value: Any) -> Any:
        if isinstance(value, ExecutionTrace):
            return {
                "strategy_events": list(value.strategy_events),
                "fills": list(value.fills),
                "open_orders": list(value.open_orders),
                "final_positions": dict(value.final_positions),
                "accounting": dict(value.accounting),
            }
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        raise TypeError(type(value).__name__)

    Path(path).write_text(
        json.dumps(result, default=encode, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Compare MockExecution with the emulator profile")
    parser.add_argument("--start", default="2025-06-01")
    parser.add_argument("--end", default="2025-07-01")
    parser.add_argument("--output", default="output/execution_adapter_comparison.json")
    args = parser.parse_args()
    result = compare_historical_profiles(
        start=args.start,
        end=args.end,
    )
    write_comparison(result, args.output)
    print(json.dumps(result, default=lambda value: value.__dict__, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
