from __future__ import annotations

from types import SimpleNamespace

import pytest

import live_trading.controller as controller_module
from live_trading.controller import LiveController
from live_trading.emulated_execution import EmulatedExecution
from live_trading.execution import SodexExecutionLayer
from live_trading.execution_comparison import ComparisonMockExecution
from live_trading.execution_contract import (
    CORE_EXECUTION_METHODS,
    ExecutionContractError,
    missing_execution_methods,
    require_execution_contract,
)
from live_trading.mock_execution import MockExecution
from live_trading.replay_engine import execution_factory_for_profile


def test_supported_live_engine_backends_satisfy_full_contract() -> None:
    for backend in (SodexExecutionLayer, ComparisonMockExecution, EmulatedExecution):
        assert missing_execution_methods(backend) == ()
        assert require_execution_contract(backend) is backend


def test_plain_mock_is_explicitly_core_only_diagnostic_backend() -> None:
    assert missing_execution_methods(
        MockExecution,
        require_trend_lifecycle=False,
    ) == ()

    missing = set(missing_execution_methods(MockExecution))
    assert {
        "place_market_entry",
        "reconcile_market_entry",
        "confirm_protective_stop",
        "emergency_flatten_known",
    }.issubset(missing)

    with pytest.raises(ExecutionContractError) as exc_info:
        require_execution_contract(MockExecution)
    assert "MockExecution" in str(exc_info.value)
    assert set(exc_info.value.missing) == missing


def test_default_replay_profile_is_full_contract_backend() -> None:
    backend = execution_factory_for_profile("legacy_mock_compatible")
    assert backend is ComparisonMockExecution
    assert missing_execution_methods(backend) == ()


def test_diagnostic_replay_profile_cannot_masquerade_as_full_backend() -> None:
    backend = execution_factory_for_profile("default_mock")
    assert backend is MockExecution
    assert missing_execution_methods(backend)


def test_live_controller_fails_before_connect_when_backend_contract_drifts(
    monkeypatch,
) -> None:
    class CoreOnlyBackend:
        clients = {}
        states = {}

        def connect(self, set_leverage: bool = False) -> None:
            raise AssertionError("contract failure must occur before connect")

        def available_margin(self, coin=None):
            return 0.0

        def get_positions(self):
            return {}

        def get_open_orders(self):
            return {}

        def get_open_orders_for(self, coin):
            return []

        def cancel_all_open_orders(self, coin):
            return 0

        def flatten_position(self, coin):
            return True

    monkeypatch.setattr(controller_module, "LiveDataGuard", lambda raw: object())
    monkeypatch.setattr(controller_module, "SodexExecutionLayer", lambda config: CoreOnlyBackend())
    config = SimpleNamespace(dry_run=True, raw={})

    with pytest.raises(ExecutionContractError) as exc_info:
        LiveController(config)

    assert "place_market_entry" in exc_info.value.missing
    assert "confirm_protective_stop" in exc_info.value.missing


def test_core_contract_names_remain_unique() -> None:
    assert len(CORE_EXECUTION_METHODS) == len(set(CORE_EXECUTION_METHODS))
