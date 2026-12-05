from __future__ import annotations

import json
from types import SimpleNamespace

from live_trading.state import clear_account_safety_latch_if_clean


def _write_state(path, *, tracked_coin=None):
    data = {
        "grid_leg": {"coin": tracked_coin} if tracked_coin else None,
        "trend_leg": None,
        "account_safety_latched": True,
        "account_safety_reason": "previous failure",
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def test_explicit_clear_succeeds_only_after_clean_exchange_read(tmp_path):
    path = tmp_path / "live_state.json"
    _write_state(path)
    execution = SimpleNamespace(
        get_positions=lambda: {},
        get_open_orders=lambda: {},
    )
    ok, detail = clear_account_safety_latch_if_clean(execution, str(path))
    assert ok is True
    assert detail == "cleared_after_clean_exchange_check"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["account_safety_latched"] is False
    assert data["account_safety_reason"] == ""


def test_explicit_clear_refuses_unmanaged_position(tmp_path):
    path = tmp_path / "live_state.json"
    _write_state(path)
    execution = SimpleNamespace(
        get_positions=lambda: {"BTC": {"quantity": 0.1}},
        get_open_orders=lambda: {},
    )
    ok, detail = clear_account_safety_latch_if_clean(execution, str(path))
    assert ok is False
    assert "unmanaged_positions=['BTC']" in detail
    assert json.loads(path.read_text(encoding="utf-8"))["account_safety_latched"] is True


def test_explicit_clear_allows_state_owned_position(tmp_path):
    path = tmp_path / "live_state.json"
    _write_state(path, tracked_coin="BTC")
    execution = SimpleNamespace(
        get_positions=lambda: {"BTC": {"quantity": 0.1}},
        get_open_orders=lambda: {"BTC": [{"clOrdID": "owned"}]},
    )
    ok, _detail = clear_account_safety_latch_if_clean(execution, str(path))
    assert ok is True


def test_explicit_clear_fails_closed_when_exchange_read_fails(tmp_path):
    path = tmp_path / "live_state.json"
    _write_state(path)

    def fail():
        raise RuntimeError("offline")

    execution = SimpleNamespace(get_positions=fail, get_open_orders=lambda: {})
    ok, detail = clear_account_safety_latch_if_clean(execution, str(path))
    assert ok is False
    assert detail.startswith("exchange_state_unavailable:RuntimeError")
    assert json.loads(path.read_text(encoding="utf-8"))["account_safety_latched"] is True
