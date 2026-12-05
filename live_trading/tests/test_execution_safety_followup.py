from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from live_trading.engine import LiveEngine, TrendLeg
from live_trading.execution import (
    ExecutionState,
    ProtectiveStopConfirmation,
    SodexExecutionLayer,
)
from weekend_grid_bot.sodex_client import (
    AmbiguousWriteError,
    SIDE_BUY,
    SIDE_SELL,
)


class ReconcileClient:
    def __init__(self, histories, trades, positions=None):
        self.histories = histories
        self.trades = trades
        self.positions = positions or [None] * len(histories)
        self.poll = -1

    def order_history_by_clord_id(self, identity):
        self.poll += 1
        return self.histories[min(self.poll, len(self.histories) - 1)]

    def recent_trades(self, limit=100):
        return self.trades[min(self.poll, len(self.trades) - 1)]

    def position_info(self, symbol_id):
        return self.positions[min(self.poll, len(self.positions) - 1)]


def reconcile_layer(client) -> SodexExecutionLayer:
    layer = object.__new__(SodexExecutionLayer)
    layer.states = {"ETH": ExecutionState("ETH", client, 11, {"tickSize": "0.05"})}
    return layer


def trade(qty, price):
    return {"clOrdID": "entry-1", "quantity": str(qty), "price": str(price)}


def terminal(status, qty, value=None):
    return {
        "clOrdID": "entry-1", "status": status,
        "executed_qty": qty, "executed_value": value,
        "average_price": None,
    }


def test_first_partial_fill_waits_for_terminal_cumulative_quantity():
    client = ReconcileClient(
        [None, terminal("EXPIRED", 0.7, 70.7)],
        [[trade(0.4, 100)], [trade(0.4, 100), trade(0.3, 102.3333333333)]],
    )
    fill = reconcile_layer(client).reconcile_market_entry(
        "ETH", SIDE_BUY, "entry-1", attempts=2, delay=0
    )
    assert fill.quantity == pytest.approx(0.7)
    assert fill.average_price == pytest.approx(101.0)
    assert fill.terminal_status == "EXPIRED"
    assert client.poll == 1


def test_partial_fill_then_expired_uses_final_executed_quantity():
    client = ReconcileClient(
        [None, terminal("EXPIRED", 0.4, 40.0)],
        [[trade(0.4, 100)], [trade(0.4, 100)]],
    )
    fill = reconcile_layer(client).reconcile_market_entry(
        "ETH", SIDE_BUY, "entry-1", attempts=2, delay=0
    )
    assert fill.quantity == pytest.approx(0.4)
    assert fill.average_price == pytest.approx(100.0)
    assert fill.terminal_status == "EXPIRED"


def test_filled_multiple_executions_use_terminal_cumulative_value():
    client = ReconcileClient(
        [terminal("FILLED", 0.7, 70.6)],
        [[trade(0.2, 100), trade(0.5, 101.2)]],
    )
    fill = reconcile_layer(client).reconcile_market_entry(
        "ETH", SIDE_BUY, "entry-1", attempts=1, delay=0
    )
    assert fill.quantity == pytest.approx(0.7)
    assert fill.average_price == pytest.approx(70.6 / 0.7)
    assert fill.terminal_status == "FILLED"


def test_terminal_order_can_lead_delayed_trades_when_executed_value_is_present():
    client = ReconcileClient([terminal("FILLED", 0.7, 71.4)], [[]])
    fill = reconcile_layer(client).reconcile_market_entry(
        "ETH", SIDE_BUY, "entry-1", attempts=1, delay=0
    )
    assert fill.quantity == pytest.approx(0.7)
    assert fill.average_price == pytest.approx(102.0)
    assert fill.source == "terminal_order"


def test_terminal_state_unavailable_never_returns_early_partial_fill():
    client = ReconcileClient(
        [None, None, None],
        [[trade(0.4, 100)], [trade(0.7, 101)], [trade(0.7, 101)]],
    )
    assert reconcile_layer(client).reconcile_market_entry(
        "ETH", SIDE_BUY, "entry-1", attempts=3, delay=0
    ) is None


def test_zero_fill_expired_is_terminal_no_fill():
    client = ReconcileClient([terminal("EXPIRED", 0.0, 0.0)], [[]], [None])
    fill = reconcile_layer(client).reconcile_market_entry(
        "ETH", SIDE_BUY, "entry-1", attempts=1, delay=0
    )
    assert fill.quantity == 0.0
    assert fill.terminal_status == "EXPIRED"


class CloseClient:
    def __init__(self, positions, *, ambiguous=False):
        self.positions = list(positions)
        self.position_calls = 0
        self.ambiguous = ambiguous
        self.close_identity = None

    def position_info(self, symbol_id):
        index = min(self.position_calls, len(self.positions) - 1)
        self.position_calls += 1
        return self.positions[index]

    def place_market_order(self, **kwargs):
        self.close_identity = kwargs["cl_ord_id"]
        if self.ambiguous:
            raise AmbiguousWriteError("ack lost")
        return {"clOrdID": self.close_identity}

    def recent_trades(self, limit=100):
        return []

    def order_history_by_clord_id(self, identity):
        return None


def test_flatten_does_not_accept_transient_zero_position_snapshot():
    long = {"quantity": 1.0, "entry_price": 100.0}
    client = CloseClient([long, None, long, None, None, None])
    layer = reconcile_layer(client)
    assert layer.flatten_position("ETH") is True
    assert client.close_identity is not None
    assert client.position_calls >= 6


def test_flatten_requires_stable_zero_before_noop_success():
    client = CloseClient([None, None, None])
    layer = reconcile_layer(client)
    assert layer.flatten_position("ETH") is True
    assert client.close_identity is None
    assert client.position_calls == 3


class CancelClient:
    def __init__(self, *, ambiguous=False, remove=True):
        self.ambiguous = ambiguous
        self.remove = remove
        self.cancelled = []

    def cancel_order(self, symbol_id, order):
        self.cancelled.append(order["clOrdID"])
        if self.ambiguous:
            raise AmbiguousWriteError("cancel ack lost")


def cancel_layer(snapshots, client):
    layer = reconcile_layer(client)
    snapshots = list(snapshots)
    calls = {"value": 0}

    def get_orders(coin):
        index = min(calls["value"], len(snapshots) - 1)
        calls["value"] += 1
        return snapshots[index]

    layer.get_open_orders_for = get_orders
    return layer, calls


def order(identity):
    return {"clOrdID": identity, "orderID": identity, "side": SIDE_BUY}


def test_cancel_confirmation_rejects_transient_empty_open_orders():
    a = order("grid-a")
    layer, calls = cancel_layer([[a], [], [a], [], [], []], CancelClient())
    assert layer.cancel_and_confirm_open_orders("ETH", delay=0) is True
    assert calls["value"] == 6


def test_cancel_ack_lost_is_reconciled_without_resend():
    a = order("grid-a")
    client = CancelClient(ambiguous=True)
    layer, _ = cancel_layer([[a], [], [], []], client)
    assert layer.cancel_and_confirm_open_orders("ETH", delay=0) is True
    assert client.cancelled == ["grid-a"]


def test_expected_grid_identity_survives_transient_empty_initial_snapshot():
    a = order("grid-a")
    client = CancelClient()
    layer, _ = cancel_layer([[], [a], [], [], []], client)
    assert layer.cancel_and_confirm_open_orders(
        "ETH", expected_clord_ids={"grid-a"}, delay=0
    ) is True
    assert client.cancelled == ["grid-a"]


def test_cancel_fails_when_original_identity_remains_active():
    a = order("grid-a")
    layer, _ = cancel_layer([[a], [a], [a], [a], [a], [a], [a]], CancelClient())
    assert layer.cancel_and_confirm_open_orders("ETH", delay=0) is False


class Sink:
    def event(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None


class StopClient:
    def __init__(self, execution, *, ambiguous_cancel=False, keep_cancelled=False):
        self.execution = execution
        self.ambiguous_cancel = ambiguous_cancel
        self.keep_cancelled = keep_cancelled

    def cancel_order(self, symbol_id, order):
        if not self.keep_cancelled:
            self.execution.orders = [
                current for current in self.execution.orders
                if current["clOrdID"] != order["clOrdID"]
            ]
        if self.ambiguous_cancel:
            raise AmbiguousWriteError("cancel ack lost")


class StopExecution:
    def __init__(self, orders, *, ambiguous_cancel=False, keep_cancelled=False):
        self.orders = list(orders)
        client = StopClient(
            self, ambiguous_cancel=ambiguous_cancel,
            keep_cancelled=keep_cancelled,
        )
        self.states = {
            "ETH": SimpleNamespace(
                client=client,
                symbol_id=11,
                symbol_info={
                    "tickSize": "0.05",
                    "stepSize": "0.01",
                    "pricePrecision": 2,
                    "quantityPrecision": 2,
                    "minQuantity": "0.01",
                    "lastTradePrice": "100",
                },
            )
        }
        self.flattened = False

    @staticmethod
    def _order_identity(value):
        return ("clOrdID", value["clOrdID"])

    def get_open_orders_for(self, coin):
        return list(self.orders)

    def confirm_order_identities_absent(self, coin, identities, **kwargs):
        active = {("clOrdID", value["clOrdID"]) for value in self.orders}
        return identities.isdisjoint(active)

    def place_stop_loss(self, coin, stop, quantity=None, **kwargs):
        self.orders.append(stop_order(
            kwargs["cl_ord_id"], stop=stop, qty=quantity,
            side=SIDE_SELL if kwargs["entry_side"] == SIDE_BUY else SIDE_BUY,
        ))

    def confirm_protective_stop(self, coin, identity, **kwargs):
        return ProtectiveStopConfirmation("STANDING", identity)

    def emergency_flatten_known(self, coin, side, quantity):
        self.flattened = True
        return True


def stop_order(identity, *, stop=95.0, qty=0.7, side=SIDE_SELL, reduce_only=True):
    return {
        "clOrdID": identity, "side": side, "stop_price": stop,
        "size": qty, "reduce_only": reduce_only, "modifier": 2,
    }


def stop_engine(execution) -> LiveEngine:
    engine = object.__new__(LiveEngine)
    engine.execution = execution
    engine.trend_leg = TrendLeg(
        "ETH", SIDE_BUY, 0.7, 100.0, 95.0, 400.0,
        datetime(2026, 8, 28, tzinfo=timezone.utc),
    )
    engine.pending_trend_entry = None
    engine.dry_run = False
    engine.persist_state = False
    engine.logger = Sink()
    engine.notifier = Sink()
    engine.last_trend_stop_utc = {}
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine._now = lambda: datetime(2026, 8, 28, tzinfo=timezone.utc)
    return engine


@pytest.mark.parametrize(
    "orders,expected_canonical",
    [
        ([stop_order("wkg-sl-good"), stop_order("wkg-sl-stale", stop=90)], "wkg-sl-good"),
        ([stop_order("wkg-sl-a"), stop_order("wkg-sl-b")], "wkg-sl-a"),
    ],
)
def test_exactly_one_stop_keeps_one_canonical_and_removes_duplicates(
    orders, expected_canonical
):
    execution = StopExecution(orders)
    engine = stop_engine(execution)
    engine._ensure_trend_stop("ETH")
    assert [value["clOrdID"] for value in execution.orders] == [expected_canonical]
    assert engine.trend_leg is not None


@pytest.mark.parametrize(
    "bad",
    [
        stop_order("wkg-sl-wrong-side", side=SIDE_BUY),
        stop_order("wkg-sl-wrong-qty", qty=0.4),
    ],
)
def test_wrong_side_or_quantity_stop_is_replaced(bad):
    execution = StopExecution([bad])
    engine = stop_engine(execution)
    engine._ensure_trend_stop("ETH")
    assert len(execution.orders) == 1
    assert execution.orders[0]["clOrdID"] != bad["clOrdID"]
    assert execution.orders[0]["side"] == SIDE_SELL
    assert execution.orders[0]["size"] == pytest.approx(0.7)


def test_ambiguous_stale_stop_cancel_is_confirmed_by_identity_absence():
    execution = StopExecution(
        [stop_order("wkg-sl-good"), stop_order("wkg-sl-stale", stop=90)],
        ambiguous_cancel=True,
    )
    engine = stop_engine(execution)
    engine._ensure_trend_stop("ETH")
    assert [value["clOrdID"] for value in execution.orders] == ["wkg-sl-good"]


def test_stale_stop_still_active_prevents_protected_state():
    execution = StopExecution(
        [stop_order("wkg-sl-good"), stop_order("wkg-sl-stale", stop=90)],
        ambiguous_cancel=True, keep_cancelled=True,
    )
    engine = stop_engine(execution)
    engine._ensure_trend_stop("ETH")
    assert execution.flattened is True
    assert engine.trend_leg is None


class TriggeredStopExecution(StopExecution):
    def __init__(self):
        super().__init__([])

    def confirm_protective_stop(self, coin, identity, **kwargs):
        self.orders = []
        return ProtectiveStopConfirmation("TRIGGERED_FLAT", identity)


def test_stop_triggered_during_confirmation_does_not_create_phantom_leg():
    execution = TriggeredStopExecution()
    engine = stop_engine(execution)
    engine.trend_leg = None
    pending = {
        "coin": "ETH", "side": SIDE_BUY, "stop_distance": 5.0,
        "equity": 400.0, "started_at": engine._now().isoformat(),
    }
    engine.pending_trend_entry = pending
    engine._protect_confirmed_trend_fill(pending, 0.7, 100.0)
    assert engine.trend_leg is None
    assert engine.pending_trend_entry is None
    assert engine.last_trend_stop_utc["ETH"]["side"] == SIDE_BUY
