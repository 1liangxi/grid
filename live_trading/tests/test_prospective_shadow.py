from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import live_trading.engine as engine_module
from live_trading.engine import LiveEngine, TrendLeg
from live_trading.prospective_shadow import (
    EVENT_KIND,
    POLICY_VERSION,
    build_prospective_shadow_observation,
)
from weekend_grid_bot.grid import GridQuantizationError
from weekend_grid_bot.sodex_client import SIDE_BUY


UTC = timezone.utc
NOW = datetime(2026, 8, 30, 12, tzinfo=UTC)


class CaptureLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object]]] = []

    def event(self, kind: str, *args: object, **fields: object) -> None:
        self.events.append((kind, fields))

    def error(self, *args: object, **kwargs: object) -> None:
        return None


def _candidate_signal(*, scheduled: str | None = None, deploy: bool = True) -> dict[str, object]:
    return {
        "deploy": deploy,
        "n_cross": 5,
        "ch_slope": 0.1,
        "n_cross_q": 0.60,
        "ch_slope_q": 0.40,
        "pos10": 0.90,
        "rng72": 0.06,
        "width": 0.04,
        "scheduled_utc": scheduled or NOW.isoformat(),
    }


def _trend_signal(*, exit_level: float = 90.0) -> dict[str, object]:
    return {
        "signal": "long",
        "atr": 1.0,
        "exit_long": False,
        "exit_short": False,
        "exit_donchian_long": exit_level,
        "exit_donchian_short": 110.0,
    }


def _trend_leg() -> TrendLeg:
    return TrendLeg(
        coin="BTC",
        side=SIDE_BUY,
        qty=1.0,
        entry=100.0,
        stop=90.0,
        equity_at_entry=400.0,
        started_at=NOW - timedelta(hours=4),
    )


def _grid_engine(*, coin: str = "ETH", trend: bool = True, enabled: bool = True) -> LiveEngine:
    engine = object.__new__(LiveEngine)
    engine._now = lambda: NOW
    engine.logger = CaptureLog()
    engine.notifier = CaptureLog()
    engine.dry_run = False
    engine.persist_state = True
    engine.enable_prospective_shadow_observation = enabled
    engine.grid_leg = None
    engine.trend_leg = _trend_leg() if trend else None
    engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
    engine.trend_signal_cache = {"BTC": _trend_signal()}
    engine.last_grid_stop = {}
    engine.config = SimpleNamespace(
        raw={"risk_budget": {}},
        symbols={
            coin: {
                "grid": {
                    "levels": 10,
                    "early_stop": {"min_hours": 8, "range_mult": 1.25, "er_max": 0.70},
                }
            }
        },
        capital_total_usd=400.0,
        leverage=3.0,
    )
    client = SimpleNamespace(
        get_ticker=lambda: {"last": 100.0, "mid": 100.0},
    )
    clients = {coin: client, "BTC": client}
    states = {
        name: SimpleNamespace(symbol_info={"tickSize": 1.0})
        for name in clients
    }
    engine.execution = SimpleNamespace(
        clients=clients,
        states=states,
        get_positions=lambda: {name: None for name in clients},
    )
    engine._entry_is_safe = lambda: True
    engine.available_margin = lambda: 400.0
    engine.notional_for_pool = lambda: 1200.0
    engine._risk_budget_config = lambda: {}
    engine._grid_session_end = lambda _coin, _signal: NOW + timedelta(days=3)
    engine._reconcile_grid = lambda initial=False: None
    engine._stop_trend = Mock(side_effect=lambda _reason: setattr(engine, "trend_leg", None))
    engine.grid_signal_cache[coin] = _candidate_signal() if coin == "ETH" else {
        "deploy": True,
        "width": 0.04,
        "rng72": 0.04,
        "scheduled_utc": NOW.isoformat(),
    }
    return engine


def test_valid_hold_observation_is_recorded_before_existing_preemption() -> None:
    engine = _grid_engine()
    with patch.object(engine_module, "build_range_weekly_grid", return_value="grid"):
        engine._start_grid("ETH", engine.grid_signal_cache["ETH"])

    prospective = [item for item in engine.logger.events if item[0] == EVENT_KIND]
    assert len(prospective) == 1
    assert prospective[0][1]["candidate_action"] == "HOLD_INCUMBENT"
    assert prospective[0][1]["intervention_applied"] is False
    engine._stop_trend.assert_called_once_with("grid_signal_priority")
    assert engine.grid_leg is not None


def test_indeterminate_observation_passes_through() -> None:
    observation = build_prospective_shadow_observation(
        active_trend=_trend_leg(),
        trend_signal=_trend_signal(exit_level=99.5),
        candidate_signal={
            **_candidate_signal(),
            "n_cross_q": 0.80,
            "ch_slope_q": 0.20,
            "pos10": 0.45,
            "rng72": 0.03,
        },
        trend_price=100.0,
        observed_utc=NOW,
    )
    assert observation["shadow_decision"]["recommendation"] == "indeterminate"
    assert observation["candidate_action"] == "PRODUCTION_PASSTHROUGH"
    assert observation["intervention_applied"] is False


def test_missing_causal_input_is_observe_only_not_hold() -> None:
    observation = build_prospective_shadow_observation(
        active_trend=_trend_leg(),
        trend_signal=None,
        candidate_signal=_candidate_signal(),
        trend_price=None,
        observed_utc=NOW,
    )
    assert observation["shadow_decision"]["recommendation"] == "observe_only"
    assert observation["candidate_action"] == "PRODUCTION_PASSTHROUGH"


@pytest.mark.parametrize("coin", ["BTC", "SOL"])
def test_non_eth_grid_has_no_prospective_eth_observation(coin: str) -> None:
    engine = _grid_engine(coin=coin)
    with patch.object(engine_module, "build_range_weekly_grid", return_value="grid"):
        engine._start_grid(coin, engine.grid_signal_cache[coin])
    assert [item for item in engine.logger.events if item[0] == EVENT_KIND] == []


def test_no_active_trend_has_no_observation() -> None:
    engine = _grid_engine(trend=False)
    with patch.object(engine_module, "build_range_weekly_grid", return_value="grid"):
        engine._start_grid("ETH", engine.grid_signal_cache["ETH"])
    assert [item for item in engine.logger.events if item[0] == EVENT_KIND] == []


def test_quantization_failure_has_no_observation_or_preemption() -> None:
    engine = _grid_engine()
    with patch.object(
        engine_module,
        "build_range_weekly_grid",
        side_effect=GridQuantizationError("synthetic quantization failure"),
    ):
        engine._start_grid("ETH", engine.grid_signal_cache["ETH"])
    assert [item for item in engine.logger.events if item[0] == EVENT_KIND] == []
    engine._stop_trend.assert_not_called()


def test_replay_mock_default_disables_observer() -> None:
    config = SimpleNamespace(raw={"runtime": {}}, capital_total_usd=400.0)
    execution = Mock()
    engine = LiveEngine(
        config,
        dry_run=False,
        guard=Mock(),
        execution=execution,
        persist_state=True,
        restore_state=False,
        enable_notifications=False,
    )
    assert engine.enable_prospective_shadow_observation is False


def test_observer_failure_is_fail_open_and_preemption_continues() -> None:
    engine = _grid_engine()
    with (
        patch.object(engine_module, "build_range_weekly_grid", return_value="grid"),
        patch.object(
            engine_module,
            "build_prospective_shadow_observation",
            side_effect=RuntimeError("observer failure"),
        ),
    ):
        engine._start_grid("ETH", engine.grid_signal_cache["ETH"])
    engine._stop_trend.assert_called_once_with("grid_signal_priority")
    assert engine.grid_leg is not None
    assert [item for item in engine.logger.events if item[0] == EVENT_KIND] == []


def test_observation_id_is_stable_for_same_logical_opportunity() -> None:
    first = build_prospective_shadow_observation(
        active_trend=_trend_leg(),
        trend_signal=_trend_signal(),
        candidate_signal=_candidate_signal(),
        trend_price=100.0,
        observed_utc=NOW,
    )
    second = build_prospective_shadow_observation(
        active_trend=_trend_leg(),
        trend_signal=_trend_signal(),
        candidate_signal=_candidate_signal(),
        trend_price=100.0,
        observed_utc=NOW + timedelta(minutes=5),
    )
    assert first["observation_id"] == second["observation_id"]
    assert first["policy_version"] == POLICY_VERSION
