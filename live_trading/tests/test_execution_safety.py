from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from live_trading.engine import LiveEngine, TrendLeg
from live_trading.execution import EntryFill, ExecutionState, SodexExecutionLayer
from weekend_grid_bot.sodex_client import (
    AmbiguousWriteError,
    OrderValidationError,
    SIDE_BUY,
    SIDE_SELL,
    SodexClient,
)


def client_with_symbol(**overrides) -> SodexClient:
    client = SodexClient.__new__(SodexClient)
    client.cfg = SimpleNamespace(account_id=7, symbol="ETH-USD")
    client._symbol_info_by_id = {}
    info = {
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
    info.update(overrides)
    client.register_symbol_info(11, info)
    return client


def limit(side=SIDE_BUY, price="100.03", quantity="1.239", identity="order-1"):
    return {
        "clOrdID": identity,
        "modifier": 1,
        "side": side,
        "type": 1,
        "timeInForce": 1,
        "price": price,
        "quantity": quantity,
        "reduceOnly": False,
        "positionSide": 1,
    }


def test_eth_non_integer_tick_and_step_are_normalized_at_send_boundary():
    client = client_with_symbol()
    buy = client.normalize_order_payload(11, limit())
    sell = client.normalize_order_payload(11, limit(side=SIDE_SELL))
    assert buy["price"] == "100"
    assert sell["price"] == "100.05"
    assert buy["quantity"] == "1.23"


def test_sol_precision_and_non_fixed_step_size():
    client = client_with_symbol(
        symbol="SOL-USD", tickSize="0.001", stepSize="0.1",
        pricePrecision=3, quantityPrecision=1, minQuantity="0.1",
        lastTradePrice="141.237",
    )
    normalized = client.normalize_order_payload(
        11, limit(price="141.2378", quantity="2.98")
    )
    assert normalized["price"] == "141.237"
    assert normalized["quantity"] == "2.9"


def test_place_orders_sends_only_boundary_normalized_values(monkeypatch):
    client = client_with_symbol()
    captured = {}

    def request(method, path, *, body, **kwargs):
        captured.update(body)
        return {"code": 0, "data": [{"clOrdID": "boundary-id", "status": "NEW"}]}

    monkeypatch.setattr(client, "_request", request)
    client.place_orders(11, [limit(identity="boundary-id")])
    sent = captured["orders"][0]
    assert sent["price"] == "100"
    assert sent["quantity"] == "1.23"


def test_min_quantity_and_min_notional_fail_closed():
    client = client_with_symbol()
    with pytest.raises(OrderValidationError, match="below minimum|rounds to zero"):
        client.normalize_order_payload(11, limit(quantity="0.009"))
    with pytest.raises(OrderValidationError, match="notional"):
        client.normalize_order_payload(11, limit(quantity="0.09"))


def test_lost_signed_post_is_reconciled_by_same_client_identity(monkeypatch):
    client = client_with_symbol()
    sends = 0

    def lost_response(*args, **kwargs):
        nonlocal sends
        sends += 1
        raise AmbiguousWriteError("response lost after acceptance")

    monkeypatch.setattr(client, "_request", lost_response)
    monkeypatch.setattr(
        client,
        "get_open_orders",
        lambda: [{"clOrdID": "same-id", "side": 1, "price": "100", "quantity": "1"}],
    )
    monkeypatch.setattr(client, "recent_trades", lambda limit=100: [])
    result = client.place_orders(11, [limit(identity="same-id")])
    assert result["reconciled"] is True
    assert sends == 1


def test_unresolved_signed_post_is_never_blindly_resent(monkeypatch):
    client = client_with_symbol()
    sends = 0

    def lost_response(*args, **kwargs):
        nonlocal sends
        sends += 1
        raise AmbiguousWriteError("response lost")

    monkeypatch.setattr(client, "_request", lost_response)
    monkeypatch.setattr(client, "get_open_orders", lambda: [])
    monkeypatch.setattr(client, "recent_trades", lambda limit=100: [])
    with pytest.raises(AmbiguousWriteError, match="not resent"):
        client.place_orders(11, [limit(identity="unknown-id")])
    assert sends == 1


def test_ambiguous_stop_response_reconciles_same_stop_identity(monkeypatch):
    client = client_with_symbol()
    sends = 0

    def lost_response(*args, **kwargs):
        nonlocal sends
        sends += 1
        raise AmbiguousWriteError("stop accepted, response lost")

    monkeypatch.setattr(client, "_request", lost_response)
    monkeypatch.setattr(
        client,
        "get_open_orders",
        lambda: [{
            "clOrdID": "stop-same-id", "side": SIDE_SELL, "modifier": 2,
            "stopPrice": "95", "quantity": "0.7", "reduceOnly": True,
        }],
    )
    monkeypatch.setattr(client, "recent_trades", lambda limit=100: [])
    result = client.place_stop_loss(
        symbol_id=11, side=SIDE_SELL, stop_price=95.03,
        quantity=0.7, cl_ord_id="stop-same-id",
    )
    assert result["reconciled"] is True
    assert sends == 1


def test_positive_short_position_quantity_is_normalized_to_signed_quantity(monkeypatch):
    client = client_with_symbol()
    monkeypatch.setattr(
        client,
        "get_positions",
        lambda: [{
            "symbolID": 11, "quantity": "0.4", "side": "SHORT",
            "entryPrice": "99.5",
        }],
    )
    position = client.position_info(11)
    assert position["quantity"] == pytest.approx(-0.4)


class StopCaptureClient:
    def __init__(self):
        self.side = None
        self.quantity = None

    def position_info(self, symbol_id):
        return None  # endpoint lag after a short entry

    def place_stop_loss(self, **kwargs):
        self.side = kwargs["side"]
        self.quantity = kwargs["quantity"]
        return {"clOrdID": kwargs["cl_ord_id"]}


def test_short_stop_side_does_not_depend_on_lagging_position_endpoint():
    layer = object.__new__(SodexExecutionLayer)
    client = StopCaptureClient()
    layer.states = {"ETH": ExecutionState("ETH", client, 11, {})}
    layer.place_stop_loss(
        "ETH", 105.0, quantity=0.7, entry_side=SIDE_SELL, cl_ord_id="stop-short"
    )
    assert client.side == SIDE_BUY
    assert client.quantity == 0.7


class NullSink:
    def event(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None


def engine_for_entry(execution) -> LiveEngine:
    engine = object.__new__(LiveEngine)
    engine._now = lambda: datetime(2026, 8, 28, tzinfo=timezone.utc)
    engine.logger = NullSink()
    engine.notifier = NullSink()
    engine.execution = execution
    engine.config = SimpleNamespace(
        raw={"trend_leg": {"risk": {"risk_per_trade": 0.01, "stop_atr_mult": 2.0}}},
        symbols={"ETH": {}},
    )
    engine.grid_leg = None
    engine.trend_leg = None
    engine.last_trend_stop_utc = {}
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.pending_trend_entry = None
    engine.persist_state = False
    engine.dry_run = False
    return engine


class PartialFillExecution:
    def __init__(
        self, *, entry_raises=False, entry_fill_none=False,
        stop_raises=False, flatten=True,
    ):
        client = SimpleNamespace(get_ticker=lambda: {"last": 100.0})
        self.clients = {"ETH": client}
        self.states = {
            "ETH": SimpleNamespace(
                symbol_info={
                    # The venue's own rounding rules: the send boundary
                    # quantizes against them, so the fixture must carry them
                    # (audit finding F03).
                    "tickSize": "0.05",
                    "stepSize": "0.01",
                    "pricePrecision": 2,
                    "quantityPrecision": 2,
                    "minQuantity": "0.01",
                    "minNotional": "10",
                    "lastTradePrice": "100",
                },
                client=client,
            )
        }
        self.entry_raises = entry_raises
        self.entry_fill_none = entry_fill_none
        self.stop_raises = stop_raises
        self.flatten_result = flatten
        self.stop = None

    def get_positions(self):
        return {"ETH": None}

    def get_open_orders(self):
        return {"ETH": []}

    def get_open_orders_for(self, coin):
        if self.stop is None or self.stop_raises:
            return []
        entry_side = self.stop["entry_side"]
        return [{
            "clOrdID": self.stop["cl_ord_id"],
            "side": SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY,
            "stop_price": self.stop["price"],
            "size": self.stop["quantity"],
            "reduce_only": True,
            "modifier": 2,
        }]

    def available_margin(self, coin=None):
        return 400.0

    def place_market_entry(self, coin, side, quantity, identity):
        if self.entry_raises:
            raise AmbiguousWriteError("lost")
        if self.entry_fill_none:
            return None
        return EntryFill(identity, 0.7, 101.25, "trades")

    def reconcile_market_entry(self, coin, side, identity):
        return EntryFill(identity, 0.7, 101.25, "trades")

    def place_stop_loss(self, coin, stop, quantity=None, **kwargs):
        if self.stop_raises:
            raise AmbiguousWriteError("stop response lost")
        self.stop = {"price": stop, "quantity": quantity, **kwargs}
        return {"clOrdID": kwargs["cl_ord_id"]}

    def confirm_protective_stop(self, coin, identity, **kwargs):
        return not self.stop_raises

    def emergency_flatten_known(self, coin, side, quantity):
        self.flattened = (coin, side, quantity)
        return self.flatten_result


def test_actual_partial_fill_drives_leg_and_protective_stop_quantity():
    execution = PartialFillExecution()
    engine = engine_for_entry(execution)
    engine._start_trend("ETH", {"signal": "long", "atr": 2.0})
    assert engine.trend_leg.qty == pytest.approx(0.7)
    assert engine.trend_leg.entry == pytest.approx(101.25)
    assert execution.stop["quantity"] == pytest.approx(0.7)
    assert execution.stop["entry_side"] == SIDE_BUY
    assert engine.trend_leg.stop == pytest.approx(97.25)


def test_ambiguous_entry_response_reconciles_without_second_entry():
    execution = PartialFillExecution(entry_raises=True)
    engine = engine_for_entry(execution)
    engine._start_trend("ETH", {"signal": "short", "atr": 2.0})
    assert engine.trend_leg.side == SIDE_SELL
    assert engine.trend_leg.qty == pytest.approx(0.7)


def test_unconfirmed_terminal_entry_quantity_fails_closed():
    execution = PartialFillExecution(entry_fill_none=True, flatten=True)
    engine = engine_for_entry(execution)
    with pytest.raises(RuntimeError, match="fill not observable"):
        engine._start_trend("ETH", {"signal": "long", "atr": 2.0})
    assert execution.flattened[0:2] == ("ETH", SIDE_BUY)
    assert engine.account_safety_latched is True
    assert engine.trend_leg is None


def test_stop_failure_emergency_flattens_confirmed_actual_quantity():
    execution = PartialFillExecution(stop_raises=True, flatten=True)
    engine = engine_for_entry(execution)
    with pytest.raises(RuntimeError, match="emergency_flatten=True"):
        engine._start_trend("ETH", {"signal": "long", "atr": 2.0})
    assert execution.flattened == ("ETH", SIDE_BUY, 0.7)
    assert engine.trend_leg is None


def test_stop_and_flatten_failure_raise_highest_safety_latch():
    execution = PartialFillExecution(stop_raises=True, flatten=False)
    engine = engine_for_entry(execution)
    with pytest.raises(RuntimeError, match="emergency_flatten=False"):
        engine._start_trend("ETH", {"signal": "long", "atr": 2.0})
    assert engine.account_safety_latched is True
    assert "CRITICAL" in engine.account_safety_reason


def test_restart_position_without_confirmed_stop_flattens_fail_closed():
    execution = PartialFillExecution(stop_raises=True, flatten=True)
    engine = engine_for_entry(execution)
    engine.pending_trend_entry = {
        "phase": "FILL_CONFIRMED", "coin": "ETH", "side": SIDE_SELL,
        "actual_qty": 0.4, "actual_entry": 99.0, "stop_distance": 4.0,
        "entry_terminal_status": "EXPIRED",
        "equity": 400.0, "started_at": engine._now().isoformat(),
        "entry_cl_ord_id": "entry-restart",
    }
    with pytest.raises(RuntimeError):
        engine._recover_pending_trend_entry()
    assert execution.flattened == ("ETH", SIDE_SELL, 0.4)
    assert engine.pending_trend_entry is None


def test_grid_disaster_loss_of_control_latches_and_keeps_leg():
    engine = engine_for_entry(PartialFillExecution())
    engine.grid_leg = SimpleNamespace(
        coin="ETH", scheduled_end_at=engine._now(), anchor=100.0
    )
    engine.grid_signal_cache = {"ETH": {"scheduled_utc": engine._now().isoformat()}}
    engine.last_grid_stop = {}
    engine.config.symbols = {
        "ETH": {"grid": {"stop_cooldown_weeks": 1}}
    }
    engine._cancel_all = lambda coin, *args: False
    engine._flatten = lambda coin: True
    engine._stop_grid("disaster_stop", stop_price=80.0)
    assert engine.grid_leg is not None
    assert engine.account_safety_latched is True
    # The reason names the exit state: what used to be only a latch now also
    # makes the retry monotone, so the next tick can only cancel and reduce
    # (audit finding F05).
    assert "exit unconfirmed" in engine.account_safety_reason
    assert engine.grid_leg.exit_pending is True
    assert engine.grid_leg.exit_reason == "disaster_stop"
