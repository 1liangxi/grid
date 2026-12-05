from __future__ import annotations

from types import SimpleNamespace

import pytest

from live_trading.execution_emulator import (
    AmbiguousAcknowledgement,
    DuplicateClientOrderId,
    ExecutionScenario,
    OrderTransition,
    SodexExecutionEmulator,
)
from live_trading.execution_semantics import (
    OrderStatus,
    ProtectiveStopState,
    SIDE_BUY,
    SIDE_SELL,
)
from weekend_grid_bot.sodex_client import SodexClient


SYMBOL = {
    "symbolID": 11,
    "symbol": "ETH-USD",
    "tickSize": "0.05",
    "stepSize": "0.01",
    "pricePrecision": 2,
    "quantityPrecision": 2,
    "minQuantity": "0.01",
    "minNotional": "10",
    "lastTradePrice": "100",
}


def emulator(scenario: ExecutionScenario | None = None) -> SodexExecutionEmulator:
    return SodexExecutionEmulator(
        symbol="ETH",
        symbol_id=11,
        symbol_metadata=SYMBOL,
        scenario=scenario,
    )


def test_production_and_emulator_share_order_normalization():
    client = SodexClient.__new__(SodexClient)
    client.cfg = SimpleNamespace(account_id=0, symbol="ETH-USD")
    client._symbol_info_by_id = {11: dict(SYMBOL)}
    raw = {
        "clOrdID": "shared-normalization",
        "side": SIDE_BUY,
        "type": 1,
        "price": "100.03",
        "quantity": "1.239",
        "reduceOnly": False,
    }

    assert client.normalize_order_payload(11, raw) == emulator().normalize_order(raw)
    assert emulator().normalize_order(raw)["price"] == "100"
    assert emulator().normalize_order(raw)["quantity"] == "1.23"


@pytest.mark.parametrize(
    "terminal,transitions,expected_quantity,expected_value",
    [
        (
            OrderStatus.FILLED,
            (
                OrderTransition.fill(OrderStatus.PARTIALLY_FILLED, "0.4", "100"),
                OrderTransition.fill(OrderStatus.FILLED, "0.6", "101"),
            ),
            "1.0",
            "100.6",
        ),
        (
            OrderStatus.EXPIRED,
            (
                OrderTransition.fill(OrderStatus.PARTIALLY_FILLED, "0.4", "100"),
                OrderTransition(OrderStatus.EXPIRED),
            ),
            "0.4",
            "40.0",
        ),
    ],
)
def test_market_partial_fill_requires_terminal_cumulative_state(
    terminal, transitions, expected_quantity, expected_value
):
    emu = emulator(ExecutionScenario(transitions={"entry-1": transitions}))
    emu.place_market_order(
        side=SIDE_BUY, quantity="1.0", client_order_id="entry-1"
    )
    first = emu.advance_order("entry-1")
    assert first["status"] == OrderStatus.PARTIALLY_FILLED.value
    assert emu.get_order_history() == []

    final = emu.advance_order("entry-1")
    assert final["status"] == terminal.value
    assert final["executedQty"] == expected_quantity
    assert final["executedValue"] == expected_value
    assert emu.get_order_history()[0] == final


def test_ambiguous_acknowledgement_accepts_exactly_one_reconcilable_order():
    emu = emulator(
        ExecutionScenario(
            ambiguous_market_placements=frozenset({"ambiguous-1"})
        )
    )
    with pytest.raises(AmbiguousAcknowledgement):
        emu.place_market_order(
            side=SIDE_BUY, quantity="1", client_order_id="ambiguous-1"
        )

    assert [order["clOrdID"] for order in emu.get_open_orders()] == ["ambiguous-1"]
    with pytest.raises(DuplicateClientOrderId):
        emu.place_market_order(
            side=SIDE_BUY, quantity="1", client_order_id="ambiguous-1"
        )
    assert len(emu.orders) == 1
    assert emu.events[-1]["kind"] == "DUPLICATE_SUBMISSION"


def test_protective_stop_can_be_accepted_with_ambiguous_acknowledgement():
    emu = emulator(
        ExecutionScenario(
            ambiguous_stop_placements=frozenset({"stop-ambiguous"})
        )
    )
    with pytest.raises(AmbiguousAcknowledgement):
        emu.place_protective_stop(
            side=SIDE_SELL,
            stop_price="95",
            quantity="1",
            client_order_id="stop-ambiguous",
        )

    assert [order["clOrdID"] for order in emu.get_open_orders()] == [
        "stop-ambiguous"
    ]
    assert len(emu.orders) == 1


def test_cancel_can_take_effect_with_ambiguous_acknowledgement():
    emu = emulator(
        ExecutionScenario(
            ambiguous_cancels=frozenset({"cancel-ambiguous"}),
            cancel_visibility_lag={"cancel-ambiguous": 1},
        )
    )
    emu.place_market_order(
        side=SIDE_BUY, quantity="1", client_order_id="cancel-ambiguous"
    )
    with pytest.raises(AmbiguousAcknowledgement):
        emu.cancel_order("cancel-ambiguous")

    assert emu.get_open_orders()[0]["clOrdID"] == "cancel-ambiguous"
    assert emu.get_open_orders() == []
    assert emu.get_order_history()[0]["status"] == OrderStatus.CANCELED.value


def test_scenario_can_deterministically_reject_order():
    emu = emulator(
        ExecutionScenario(
            transitions={"reject-1": (OrderTransition(OrderStatus.REJECTED),)}
        )
    )
    emu.place_market_order(
        side=SIDE_BUY, quantity="1", client_order_id="reject-1"
    )
    rejected = emu.advance_order("reject-1")

    assert rejected["status"] == OrderStatus.REJECTED.value
    assert rejected["executedQty"] == "0"
    assert emu.get_open_orders() == []


def test_cancelled_order_can_remain_temporarily_visible():
    emu = emulator(
        ExecutionScenario(cancel_visibility_lag={"cancel-1": 2})
    )
    emu.place_market_order(
        side=SIDE_BUY, quantity="1", client_order_id="cancel-1"
    )
    emu.cancel_order("cancel-1")

    assert [order["clOrdID"] for order in emu.get_open_orders()] == ["cancel-1"]
    assert [order["clOrdID"] for order in emu.get_open_orders()] == ["cancel-1"]
    assert emu.get_open_orders() == []
    assert emu.get_order_history()[0]["status"] == OrderStatus.CANCELED.value


def test_position_visibility_lags_fill_and_explicit_nonzero_is_not_flat():
    scenario = ExecutionScenario(
        transitions={
            "entry-1": (
                OrderTransition.fill(OrderStatus.FILLED, "1", "100"),
            ),
            "stop-1": (),
        },
        position_visibility_lag={"entry-1": 1},
    )
    emu = emulator(scenario)
    emu.place_market_order(
        side=SIDE_BUY, quantity="1", client_order_id="entry-1"
    )
    emu.advance_order("entry-1")
    assert emu.position_info() is None
    assert emu.position_info()["quantity"] == 1.0

    emu.place_protective_stop(
        side=SIDE_SELL,
        stop_price="95",
        quantity="0.8",
        client_order_id="stop-1",
    )
    assert emu.protective_stop_status("stop-1") == ProtectiveStopState.STANDING
    emu.trigger_stop("stop-1")
    assert (
        emu.protective_stop_status("stop-1")
        == ProtectiveStopState.TRIGGERED_POSITION_OPEN
    )
    assert emu.position_info()["quantity"] == pytest.approx(0.2)


def test_global_protective_stop_triggers_full_position_flat():
    scenario = ExecutionScenario(
        transitions={
            "entry-1": (
                OrderTransition.fill(OrderStatus.FILLED, "1", "100"),
            )
        }
    )
    emu = emulator(scenario)
    emu.place_market_order(
        side=SIDE_BUY, quantity="1", client_order_id="entry-1"
    )
    emu.advance_order("entry-1")
    emu.place_protective_stop(
        side=SIDE_SELL,
        stop_price="95",
        quantity=None,
        client_order_id="global-stop",
    )
    assert emu.protective_stop_status("global-stop") == ProtectiveStopState.STANDING
    emu.trigger_stop("global-stop")
    assert (
        emu.protective_stop_status("global-stop")
        == ProtectiveStopState.TRIGGERED_FLAT
    )
    assert emu.position_info() is None


def test_oversized_reduce_only_stop_uses_one_effective_execution_quantity():
    emu = emulator(
        ExecutionScenario(
            transitions={
                "entry-1": (
                    OrderTransition.fill(OrderStatus.FILLED, "1", "100"),
                )
            }
        )
    )
    emu.place_market_order(
        side=SIDE_BUY, quantity="1", client_order_id="entry-1"
    )
    emu.advance_order("entry-1")
    emu.place_protective_stop(
        side=SIDE_SELL,
        stop_price="95",
        quantity="1.2",
        client_order_id="oversized-stop",
    )
    emu.trigger_stop("oversized-stop")

    report = emu.orders["oversized-stop"].report
    trade = emu.recent_trades()[-1]
    assert report.status == OrderStatus.EXPIRED
    assert str(report.requested_quantity) == "1.2"
    assert str(report.executed_quantity) == "1"
    assert trade["quantity"] == "1"
    assert emu.position_info() is None


def test_same_scenario_replays_to_identical_state():
    scenario = ExecutionScenario(
        transitions={
            "entry-1": (
                OrderTransition.fill(OrderStatus.PARTIALLY_FILLED, "0.4", "100"),
                OrderTransition.fill(OrderStatus.FILLED, "0.6", "101"),
            )
        },
        position_visibility_lag={"entry-1": 1},
    )

    def run_once():
        emu = emulator(scenario)
        emu.place_market_order(
            side=SIDE_BUY, quantity="1", client_order_id="entry-1"
        )
        emu.advance_all()
        emu.advance_all()
        emu.position_info()
        emu.position_info()
        return emu.snapshot()

    assert run_once() == run_once()
