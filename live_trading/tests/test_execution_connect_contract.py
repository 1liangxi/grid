from __future__ import annotations

import json
from types import SimpleNamespace

import live_trading.execution as execution_module
from live_trading.execution import SIDE_BUY, SodexExecutionLayer


class _FakeLiveConfig:
    leverage = 7
    symbols = {"BTC": {}, "ETH": {}}

    def sodex_cfg(self, coin: str):
        return SimpleNamespace(coin=coin)


class _FakeSodexClient:
    SYMBOL_IDS = {"BTC": 101, "ETH": 202}

    def __init__(self, cfg) -> None:
        self.coin = cfg.coin
        self.leverage_calls: list[tuple[int, float]] = []
        self.raw_place_calls: list[tuple[int, list[dict]]] = []
        self.on_place = None

    def resolve_symbol_id(self):
        symbol_id = self.SYMBOL_IDS[self.coin]
        return symbol_id, {"symbol": self.coin, "tickSize": "0.5"}

    def set_leverage(self, symbol_id: int, leverage: float) -> None:
        self.leverage_calls.append((symbol_id, leverage))

    def place_orders(self, symbol_id: int, orders: list[dict]):
        copied = [dict(order) for order in orders]
        if self.on_place is not None:
            self.on_place(symbol_id, copied)
        self.raw_place_calls.append((symbol_id, copied))
        return {"orders": copied}


def _layer(monkeypatch) -> SodexExecutionLayer:
    monkeypatch.setattr(execution_module, "SodexClient", _FakeSodexClient)
    return SodexExecutionLayer(_FakeLiveConfig())


def test_connect_installs_wrapper_states_and_optional_leverage(monkeypatch) -> None:
    """Production connect must install the order-boundary wrapper exactly once."""

    layer = _layer(monkeypatch)
    assert layer.states == {}

    layer.connect(set_leverage=True)

    for coin, symbol_id in _FakeSodexClient.SYMBOL_IDS.items():
        client = layer.clients[coin]
        state = layer.states[coin]
        assert state.symbol == coin
        assert state.client is client
        assert state.symbol_id == symbol_id
        assert state.symbol_info["symbol"] == coin
        assert client.leverage_calls == [(symbol_id, _FakeLiveConfig.leverage)]
        assert coin in layer._wrapped_place_orders
        assert getattr(client.place_orders, "__name__", "") == "wrapped"

    btc_place_orders = layer.clients["BTC"].place_orders
    eth_place_orders = layer.clients["ETH"].place_orders

    # Reconnecting is allowed, but must not stack a second wrapper or silently
    # change leverage when set_leverage=False.
    layer.connect(set_leverage=False)

    assert layer.clients["BTC"].place_orders is btc_place_orders
    assert layer.clients["ETH"].place_orders is eth_place_orders
    assert layer.clients["BTC"].leverage_calls == [(101, _FakeLiveConfig.leverage)]
    assert layer.clients["ETH"].leverage_calls == [(202, _FakeLiveConfig.leverage)]


def test_connected_grid_write_is_reidentified_and_journaled_before_exchange(
    monkeypatch,
) -> None:
    """Exercise the safety behavior that only exists after connect() wiring."""

    layer = _layer(monkeypatch)
    layer.connect(set_leverage=False)
    client = layer.clients["BTC"]
    observed: dict[str, object] = {}

    def observe_raw_exchange_write(symbol_id: int, orders: list[dict]) -> None:
        journal_path = layer._pending_grid_journal_path
        with open(journal_path, encoding="utf-8") as stream:
            observed["journal_during_write"] = json.load(stream)
        observed["symbol_id"] = symbol_id
        observed["orders"] = [dict(order) for order in orders]

    client.on_place = observe_raw_exchange_write
    monkeypatch.setattr(execution_module.time, "time", lambda: 1234.5)

    order = {
        "clOrdID": "livegrid-BTC-engine-placeholder",
        "side": SIDE_BUY,
        "price": "100.0",
        "quantity": "0.01",
    }
    result = client.place_orders(101, [order])

    final_identity = "livegrid-BTC-1234500-1"
    assert order["clOrdID"] == final_identity
    assert observed["symbol_id"] == 101
    assert observed["orders"] == [
        {
            "clOrdID": final_identity,
            "side": SIDE_BUY,
            "price": "100.0",
            "quantity": "0.01",
        }
    ]
    assert result["orders"][0]["clOrdID"] == final_identity

    # The durable record must exist before the raw exchange write is entered.
    assert observed["journal_during_write"] == {
        final_identity: {
            "coin": "BTC",
            "order": {
                "clOrdID": final_identity,
                "price": "100.0",
                "quantity": "0.01",
                "side": SIDE_BUY,
            },
        }
    }

    # A successful exchange return resolves the pre-write journal entry.
    with open(layer._pending_grid_journal_path, encoding="utf-8") as stream:
        assert json.load(stream) == {}
