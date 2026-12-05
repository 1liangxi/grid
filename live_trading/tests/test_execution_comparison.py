from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from live_trading.bar_execution_scenarios import legacy_mock_compatible_transitions
from live_trading.emulated_execution import EmulatedExecution
from live_trading.execution_comparison import (
    ExecutionTrace,
    compare_legacy_profiles,
    compare_traces,
    run_legacy_parity_fixture,
)
from live_trading.mock_execution import MockExecution
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


def config():
    return SimpleNamespace(
        capital_total_usd=400.0,
        raw={"fees": {"maker": 0.001, "taker": 0.002, "funding_baseline_hourly": 0.0001}},
        symbols={"BTC": {}, "ETH": {}, "SOL": {}},
    )


def test_buy_and_sell_bar_crossing_is_insertion_ordered():
    transitions = legacy_mock_compatible_transitions(
        {"high": 102, "low": 98},
        [
            {"clOrdID": "buy", "side": SIDE_BUY, "price": 99, "size": 1},
            {"clOrdID": "sell", "side": SIDE_SELL, "price": 101, "size": 1},
        ],
        position_quantity=0,
    )
    assert [item.client_order_id for item in transitions] == ["buy", "sell"]
    assert [item.quantity for item in transitions] == [1, 1]


def test_same_bar_stop_and_limit_follow_open_order_ordering():
    transitions = legacy_mock_compatible_transitions(
        {"high": 102, "low": 94},
        [
            {
                "clOrdID": "stop", "side": SIDE_SELL,
                "stop_price": 95, "size": 1,
            },
            {"clOrdID": "limit", "side": SIDE_SELL, "price": 101, "size": 1},
        ],
        position_quantity=1,
    )
    # MockClient iterates insertion order; after the stop closes the long, the
    # non-reduce-only sell still opens a short in the same bar.
    assert [item.client_order_id for item in transitions] == ["stop", "limit"]

def test_legacy_adapter_fixture_has_zero_structural_and_accounting_divergence():
    result = compare_legacy_profiles(config())
    assert result["structural"]["divergence_count"] == 0
    assert result["accounting"]["divergence_count"] == 0
    assert result["divergence_count"] == 0


def test_comparison_detects_manual_structural_divergence():
    trace = run_legacy_parity_fixture(MockExecution(config()))
    changed = replace(trace, strategy_events=trace.strategy_events + ("manual-divergence",))
    result = compare_traces(trace, changed)
    assert result["structural"]["divergence_count"] == 1
    assert result["divergence_count"] >= 1


def test_comparison_reports_first_fill_divergence_as_structural():
    left = ExecutionTrace(
        strategy_events=("2025-01-01T00:00:00Z:grid_start:ETH:",),
        fills=({
            "sequence": 1, "replay_timestamp": "2025-01-01T00:01:00Z",
            "coin": "ETH", "clOrdID": "a", "side": SIDE_BUY,
            "quantity": 1.0, "fill_price": 100.0,
            "order_kind": "market", "reduceOnly": False,
            "position_before": 0.0, "position_after": 1.0,
        },),
        open_orders=(), final_positions={}, accounting={},
    )
    right = replace(left, fills=())
    result = compare_traces(left, right)
    assert result["structural"]["divergence_count"] == 1
    assert result["first_fill_divergence"]["index"] == 0
    assert result["first_fill_divergence"]["replay_timestamp"] == "2025-01-01T00:01:00Z"


def test_comparison_reports_event_timestamp_divergence():
    left = ExecutionTrace(
        strategy_events=("2025-01-01T00:00:00Z:grid_start:ETH:",),
        fills=(), open_orders=(), final_positions={}, accounting={},
    )
    right = replace(left, strategy_events=("2025-01-01T00:01:00Z:grid_start:ETH:",))
    result = compare_traces(left, right)
    assert result["structural"]["divergence_count"] == 1


def test_synthetic_fill_trace_has_deterministic_execution_fields():
    trace = run_legacy_parity_fixture(MockExecution(config()))
    assert trace.fills
    first = trace.fills[0]
    assert {
        "sequence", "replay_timestamp", "coin", "clOrdID", "side",
        "quantity", "fill_price", "order_kind", "reduceOnly",
        "position_before", "position_after",
    }.issubset(first)
    assert first["sequence"] == 1
    assert first["order_kind"] == "market"


def test_adapter_final_state_has_no_open_orders_or_position():
    execution = EmulatedExecution(config())
    trace = run_legacy_parity_fixture(execution)
    assert trace.open_orders == ()
    assert trace.final_positions["ETH"] is None


def test_comparison_result_can_be_written_without_touching_default_artifact(tmp_path):
    from live_trading.execution_comparison import write_comparison

    result = compare_legacy_profiles(config())
    output = tmp_path / "execution_adapter_comparison.json"
    write_comparison(result, output)
    assert output.exists()
    assert "live_engine_replay_report.json" not in output.read_text(encoding="utf-8")
