"""SODEX client helpers: place-response parsing / margin fallback."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from weekend_grid_bot.sodex_client import SodexApiError, SodexClient  # noqa: E402


def test_parse_place_results_nested_list():
    result = {
        "code": 0,
        "data": {
            "orders": [
                {"clOrdID": "abc", "orderID": 42, "status": "NEW", "origQty": "0.00024"},
                {"clOrdID": "def", "orderID": 43, "status": "REJECTED", "quantity": "0"},
            ]
        },
    }
    parsed = SodexClient._parse_place_results(result)
    assert len(parsed) == 2
    assert parsed[0]["clOrdID"] == "abc"
    assert parsed[0]["status"] == "NEW"
    assert parsed[1]["status"] == "REJECTED"


def test_parse_place_results_explicit_failure():
    assert SodexClient._parse_place_results({"success": False, "error": "no margin"}) == []
    assert SodexClient._parse_place_results({"ok": False}) == []


def test_parse_place_results_unknown_shape():
    assert SodexClient._parse_place_results({"code": 0}) == []
    assert SodexClient._parse_place_results("boom") == []


def test_parse_place_results_flat_list():
    parsed = SodexClient._parse_place_results(
        [{"clOrdID": "x1", "orderID": 1, "status": "ACCEPTED"}]
    )
    assert parsed[0]["clOrdID"] == "x1"


def test_available_margin_state_api(monkeypatch):
    client = SodexClient.__new__(SodexClient)
    client.user_address = "0xabc"
    client.cfg = SimpleNamespace(account_id=0)

    def fake_request(method, path, body=None, **kwargs):
        return {"code": 0, "data": {"am": "21.9044249"}}

    monkeypatch.setattr(client, "_request", fake_request)
    assert client.available_margin() == 21.9044249


def test_available_margin_fallback_balance(monkeypatch):
    client = SodexClient.__new__(SodexClient)
    client.user_address = "0xabc"
    client.cfg = SimpleNamespace(account_id=0)

    def failing_request(method, path, body=None, **kwargs):
        raise SodexApiError("state api down")

    monkeypatch.setattr(client, "_request", failing_request)
    monkeypatch.setattr(client, "available_balance", lambda: 132.65)
    assert client.available_margin() == 132.65


def test_order_history_normalizes_terminal_execution_fields(monkeypatch):
    client = SodexClient.__new__(SodexClient)
    client.user_address = "0xabc"
    client.cfg = SimpleNamespace(account_id=0, symbol="ETH-USD")
    monkeypatch.setattr(
        client,
        "_request",
        lambda *args, **kwargs: [{
            "clOrdID": "entry-1", "side": 1, "status": "EXPIRED",
            "executedQty": "0.7", "executedValue": "70.7",
        }],
    )
    order = client.order_history_by_clord_id("entry-1")
    assert order["status"] == "EXPIRED"
    assert order["executed_qty"] == 0.7
    assert order["executed_value"] == 70.7


def test_position_info_rejects_unlabeled_nonzero_position(monkeypatch):
    client = SodexClient.__new__(SodexClient)
    client.cfg = SimpleNamespace(symbol="BTC-USD")
    monkeypatch.setattr(client, "get_positions", lambda: [{"quantity": "1"}])
    with pytest.raises(SodexApiError, match="缺少 symbol/symbolID"):
        client.position_info(7)


def test_position_info_skips_unlabeled_zero_then_matches_symbol(monkeypatch):
    client = SodexClient.__new__(SodexClient)
    client.cfg = SimpleNamespace(symbol="BTC-USD")
    monkeypatch.setattr(
        client,
        "get_positions",
        lambda: [
            {"quantity": "0"},
            {"symbolID": 7, "quantity": "2", "side": 1, "entryPrice": "100"},
        ],
    )
    position = client.position_info(7)
    assert position is not None
    assert position["quantity"] == 2.0
    assert position["entry_price"] == 100.0
