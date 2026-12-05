from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from live_trading.state import load_state


def _engine() -> SimpleNamespace:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    execution = SimpleNamespace(
        states={
            "BTC": SimpleNamespace(symbol_info={"tickSize": "1"}),
            "ETH": SimpleNamespace(symbol_info={"tickSize": "1"}),
        }
    )
    return SimpleNamespace(
        execution=execution,
        grid_leg=None,
        trend_leg=None,
        grid_signal_cache={"BTC": {}, "ETH": {}, "SOL": {}},
        trend_signal_cache={},
        last_trend_stop_utc={},
        last_grid_stop={},
        pending_decisions={},
        last_monitor={},
        pending_trend_entry=None,
        last_eval_utc=start,
        account_safety_latched=False,
        account_safety_reason="",
        _grid_session_end=lambda coin, signal, started_at: started_at
        + timedelta(days=7 if coin == "BTC" else 3),
    )


def test_malformed_json_latches_without_rewriting_file(tmp_path) -> None:
    path = tmp_path / "live_state.json"
    raw = "{not-json"
    path.write_text(raw, encoding="utf-8")
    engine = _engine()
    original_eval = engine.last_eval_utc

    assert load_state(engine, str(path)) is False
    assert engine.account_safety_latched is True
    assert engine.account_safety_reason.startswith("state_restore_failed:JSONDecodeError:")
    assert engine.grid_leg is None
    assert engine.trend_leg is None
    assert engine.last_eval_utc == original_eval
    assert path.read_text(encoding="utf-8") == raw


def test_invalid_grid_state_is_transactional_and_fail_closed(tmp_path) -> None:
    path = tmp_path / "live_state.json"
    path.write_text(
        json.dumps(
            {
                "last_eval_utc": "2026-09-12T00:00:00+00:00",
                "grid_leg": {
                    "coin": "BTC",
                    "anchor": 100.0,
                    "width": 0.10,
                    "levels": 5,
                    "notional": 1000.0,
                    "started_at": "not-a-timestamp",
                    "size_base": 1.0,
                },
            }
        ),
        encoding="utf-8",
    )
    engine = _engine()
    original_eval = engine.last_eval_utc

    assert load_state(engine, str(path)) is False
    assert engine.account_safety_latched is True
    assert "ValueError" in engine.account_safety_reason
    assert engine.grid_leg is None
    assert engine.trend_leg is None
    assert engine.last_eval_utc == original_eval


def test_unknown_persisted_coin_latches_instead_of_raising(tmp_path) -> None:
    path = tmp_path / "live_state.json"
    path.write_text(
        json.dumps(
            {
                "grid_leg": {
                    "coin": "DOGE",
                    "anchor": 100.0,
                    "width": 0.10,
                    "levels": 5,
                    "notional": 1000.0,
                    "started_at": "2026-09-12T00:00:00+00:00",
                    "size_base": 1.0,
                }
            }
        ),
        encoding="utf-8",
    )
    engine = _engine()

    assert load_state(engine, str(path)) is False
    assert engine.account_safety_latched is True
    assert "KeyError" in engine.account_safety_reason
    assert engine.grid_leg is None


def test_valid_trend_only_state_restores_normally(tmp_path) -> None:
    path = tmp_path / "live_state.json"
    path.write_text(
        json.dumps(
            {
                "last_eval_utc": "2026-09-12T00:00:00+00:00",
                "trend_leg": {
                    "coin": "BTC",
                    "side": 1,
                    "qty": 0.01,
                    "entry": 60000.0,
                    "stop": 59000.0,
                    "equity_at_entry": 1000.0,
                    "started_at": "2026-09-12T00:00:00+00:00",
                },
                "grid_signal_cache": {"BTC": {"deploy": False}},
                "trend_signal_cache": {"BTC": {"side": 1}},
                "account_safety_latched": False,
                "account_safety_reason": "",
            }
        ),
        encoding="utf-8",
    )
    engine = _engine()

    assert load_state(engine, str(path)) is True
    assert engine.trend_leg is not None
    assert engine.trend_leg.coin == "BTC"
    assert engine.trend_leg.qty == 0.01
    assert engine.last_eval_utc == datetime(2026, 9, 12, tzinfo=timezone.utc)
    assert engine.account_safety_latched is False
