from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from live_trading.engine import LiveEngine
from live_trading.replay_engine import (
    _close_active_trend_attribution,
    _start_trend_with_attribution,
    _validate_trend_tick_lifecycle,
)
from tools.strategy_edge_audit import (
    STRATEGY_LEGS,
    WINDOWS,
    aggregate_leg_summaries,
    build_edge_audit_plan,
    copy_verified_model_bundle,
    summarize_standalone_report,
    verify_model_bundle,
)


def _trace(record: dict[str, object]) -> dict[str, object]:
    return {
        "records": [record],
        "outcome_counts": {"generated": 1, "loaded": 0, "invoked": 1, "evaluated": 1, "failed": 0},
        "scheduled_decision_count": 1,
    }


def test_frozen_windows_and_legs_are_exact() -> None:
    assert len(WINDOWS) == 10
    assert list(STRATEGY_LEGS) == [
        "BTC_GRID",
        "ETH_GRID",
        "SOL_GRID",
        "BTC_TREND",
        "ETH_TREND",
        "SOL_TREND",
    ]
    assert WINDOWS[0] == {"window": "w0", "start": "2023-01-01", "end": "2023-05-01"}
    assert WINDOWS[-1] == {"window": "discovery_2026", "start": "2026-01-01", "end": "2026-08-16"}


def test_edge_audit_plan_identity_is_deterministic() -> None:
    kwargs = {
        "repo_sha": "a" * 40,
        "tree_sha": "b" * 40,
        "config_sha256": "c" * 64,
        "market_db_sha256": "d" * 64,
        "market_db_size_bytes": 10,
        "dependency_lock_sha256": "e" * 64,
    }
    assert build_edge_audit_plan(**kwargs) == build_edge_audit_plan(**kwargs)


@pytest.mark.parametrize("mismatch", ["sha", "size", "traversal"])
def test_model_bundle_verification_fails_closed(tmp_path: Path, mismatch: str) -> None:
    model_root = tmp_path / "models"
    model_root.mkdir()
    model = model_root / "sol.pkl"
    model.write_bytes(b"model")
    record: dict[str, object] = {
        "model_path": "sol.pkl",
        "as_of": "2026-01-01T00:00:00Z",
        "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "size_bytes": model.stat().st_size,
    }
    if mismatch == "sha":
        record["sha256"] = "0" * 64
    elif mismatch == "size":
        record["size_bytes"] = model.stat().st_size + 1
    else:
        record["model_path"] = "../escape.pkl"
    with pytest.raises(ValueError):
        verify_model_bundle(_trace(record), model_root=model_root)


def test_model_copy_uses_distinct_ordinary_destination(tmp_path: Path) -> None:
    source_root = tmp_path / "source-models"
    destination_root = tmp_path / "destination-models"
    source_root.mkdir()
    model = source_root / "sol.pkl"
    model.write_bytes(b"model")
    record = {
        "model_path": "sol.pkl",
        "as_of": "2026-01-01T00:00:00Z",
        "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "size_bytes": model.stat().st_size,
    }
    reuse_path = tmp_path / "model-reuse.json"
    entries = copy_verified_model_bundle(
        _trace(record),
        source_root=source_root,
        destination_root=destination_root,
        reuse_path=reuse_path,
    )
    copied = destination_root / "sol.pkl"
    assert entries[0]["logical_path"] == "sol.pkl"
    assert copied.read_bytes() == model.read_bytes()
    assert not copied.samefile(model)
    assert json.loads(reuse_path.read_text(encoding="utf-8"))["mode"] == (
        "WINDOW_LOCAL_VERIFIED_REUSE"
    )


def test_standalone_aggregation_is_descriptive_and_not_a_winner_score() -> None:
    summaries = []
    for index in range(10):
        summaries.append(
            {
                "window": f"w{index}",
                "activity_status": "OBSERVED" if index < 2 else "NO_ACTIVITY",
                "episodes": 1 if index < 2 else 0,
                "episode_contributions": [[10.0], [-2.0]][index] if index < 2 else [],
                "positive_episodes": 1 if index == 0 else 0,
                "negative_episodes": 1 if index == 1 else 0,
                "zero_episodes": 0,
                "open_at_window_end_episodes": 0,
                "return_pct": 1.0 if index == 0 else -1.0 if index == 1 else 0.0,
                "max_drawdown_pct": -2.0,
                "fills": 2,
                "turnover": 3.0,
                "fees": 0.1,
                "funding": 0.2,
                "total_episode_contribution": 10.0 if index == 0 else -2.0 if index == 1 else 0.0,
                "attribution_reconciliation_error_usd": 0.0,
            }
        )
    aggregate = aggregate_leg_summaries(summaries, only_strategy_leg="BTC_GRID")
    assert aggregate["activity_windows"] == 2
    assert aggregate["profitable_windows"] == 1
    assert aggregate["losing_windows"] == 1
    assert aggregate["flat_windows"] == 8
    assert aggregate["total_episode_contribution"] == pytest.approx(8.0)
    assert "not compounded live performance" in aggregate["window_return_aggregation"]


def test_standalone_report_rejects_non_target_strategy_start() -> None:
    report = {
        "errors": 0,
        "events": [{"type": "grid_start", "coin": "ETH"}],
        "performance": {},
        "attribution": {"by_strategy": {}, "legs": []},
    }
    with pytest.raises(ValueError):
        summarize_standalone_report(report, only_strategy_leg="BTC_GRID")


def test_repeated_noop_trend_start_does_not_create_attribution_episode() -> None:
    class Execution:
        equity_value = 400.0

        def equity(self) -> float:
            return self.equity_value

    class Engine:
        trend_leg = None

    engine = Engine()
    execution = Execution()
    active_attribution: dict[str, dict[str, object]] = {}
    events: list[dict[str, object]] = []
    signal = {"signal": "long"}
    now = SimpleNamespace(isoformat=lambda: "2026-08-30T12:00:00+00:00")

    def production_start(_coin: str, _signal: dict[str, object]) -> None:
        if engine.trend_leg is None:
            engine.trend_leg = SimpleNamespace(coin="BTC")

    _start_trend_with_attribution(
        engine=engine,
        original_start_trend=production_start,
        coin="BTC",
        signal=signal,
        execution=execution,
        replay_now=now,
        active_attribution=active_attribution,
        events=events,
    )
    original_equity_before = active_attribution["trend"]["equity_before"]
    execution.equity_value = 405.0
    for _ in range(3):
        _start_trend_with_attribution(
            engine=engine,
            original_start_trend=production_start,
            coin="BTC",
            signal=signal,
            execution=execution,
            replay_now=now,
            active_attribution=active_attribution,
            events=events,
        )
    assert len(events) == 1
    assert active_attribution["trend"]["equity_before"] == original_equity_before == 400.0
    execution.equity_value = 410.0
    contribution = execution.equity() - float(active_attribution["trend"]["equity_before"])
    assert contribution == 10.0


def _wire_trend_stop_logger(
    *,
    execution: object,
    active_attribution: dict[str, dict[str, object]],
    contributions: list[dict[str, object]],
    events: list[dict[str, object]],
    lifecycle_violations: list[dict[str, object]],
    now: object,
) -> object:
    def event(kind: str, **kwargs: object) -> None:
        if kind == "trend_stop":
            _close_active_trend_attribution(
                coin=kwargs.get("coin"),
                reason=kwargs.get("reason"),
                replay_now=now,
                execution=execution,
                active_attribution=active_attribution,
                contributions=contributions,
                events=events,
                lifecycle_violations=lifecycle_violations,
            )

    return event


def test_explicit_stop_closes_attribution_once_from_logger_event() -> None:
    execution = SimpleNamespace(initial_equity=400.0, equity=lambda: 410.0)
    active_attribution = {
        "trend": {
            "strategy": "BTC_trend",
            "coin": "BTC",
            "equity_before": 400.0,
        }
    }
    contributions: list[dict[str, object]] = []
    events: list[dict[str, object]] = []
    violations: list[dict[str, object]] = []
    now = SimpleNamespace(isoformat=lambda: "2026-08-30T12:00:00+00:00")
    engine = SimpleNamespace(
        trend_leg=SimpleNamespace(coin="BTC"),
        dry_run=True,
        logger=SimpleNamespace(),
        notifier=SimpleNamespace(event=lambda *args: None),
        # This double exercises attribution, not account ownership; the real
        # engine's guard is a class method and is verified in
        # test_prelive_audit_f04_f06.py.
        _require_account_control=lambda: None,
    )
    engine.logger.event = _wire_trend_stop_logger(
        execution=execution,
        active_attribution=active_attribution,
        contributions=contributions,
        events=events,
        lifecycle_violations=violations,
        now=now,
    )

    LiveEngine._stop_trend(engine, "trend_exit")
    LiveEngine._stop_trend(engine, "trend_exit")

    assert engine.trend_leg is None
    assert len(contributions) == 1
    assert contributions[0]["contribution_usd"] == pytest.approx(10.0)
    assert len(events) == 1
    assert events[0]["reason"] == "trend_exit"
    assert active_attribution == {}
    assert violations == []


def test_native_sl_stop_closes_attribution_through_check_trend_risk() -> None:
    execution = SimpleNamespace(
        initial_equity=400.0,
        equity=lambda: 410.0,
        get_positions=lambda: {"SOL": {"quantity": 0.0}},
    )
    active_attribution = {
        "trend": {
            "strategy": "SOL_trend",
            "coin": "SOL",
            "equity_before": 400.0,
        }
    }
    contributions: list[dict[str, object]] = []
    events: list[dict[str, object]] = []
    violations: list[dict[str, object]] = []
    now = SimpleNamespace(isoformat=lambda: "2026-08-30T12:00:00+00:00")
    engine = SimpleNamespace(
        trend_leg=SimpleNamespace(coin="SOL", side=1),
        execution=execution,
        last_trend_stop_utc={},
        _now=lambda: now,
        logger=SimpleNamespace(),
        notifier=SimpleNamespace(event=lambda *args: None),
    )
    engine.logger.event = _wire_trend_stop_logger(
        execution=execution,
        active_attribution=active_attribution,
        contributions=contributions,
        events=events,
        lifecycle_violations=violations,
        now=now,
    )

    LiveEngine._check_trend_risk(engine)

    assert engine.trend_leg is None
    assert len(contributions) == 1
    assert contributions[0]["contribution_usd"] == pytest.approx(10.0)
    assert len(events) == 1
    assert events[0]["reason"] == "native_sl_filled"
    assert active_attribution == {}
    assert violations == []


def test_missing_trend_stop_transition_is_recorded_as_lifecycle_violation() -> None:
    violations: list[dict[str, object]] = []
    _validate_trend_tick_lifecycle(
        before_leg=SimpleNamespace(coin="BTC"),
        after_leg=None,
        tick_events=[],
        lifecycle_violations=violations,
    )
    assert violations[0]["type"] == "trend_active_to_none_without_exact_stop"


def test_trend_stop_without_active_attribution_is_recorded_as_violation() -> None:
    violations: list[dict[str, object]] = []
    events: list[dict[str, object]] = []
    contributions: list[dict[str, object]] = []
    now = SimpleNamespace(isoformat=lambda: "2026-08-30T12:00:00+00:00")

    assert not _close_active_trend_attribution(
        coin="BTC",
        reason="trend_exit",
        replay_now=now,
        execution=SimpleNamespace(initial_equity=400.0, equity=lambda: 410.0),
        active_attribution={},
        contributions=contributions,
        events=events,
        lifecycle_violations=violations,
    )
    assert violations[0]["type"] == "trend_stop_without_active_attribution"
    assert contributions == []
    assert events == []


def _valid_trend_report(
    *,
    reconciliation: object = 0.0,
    starts: int = 1,
    legs: int = 1,
    lifecycle_violations: int = 0,
) -> dict[str, object]:
    return {
        "errors": 0,
        "lifecycle_violations": lifecycle_violations,
        "events": [{"type": "trend_start", "coin": "BTC"} for _ in range(starts)],
        "performance": {"return_pct": 1.0, "max_drawdown_pct": -1.0},
        "attribution": {
            "reconciliation_error_usd": reconciliation,
            "by_strategy": {"BTC_trend": 5.0} if legs else {},
            "legs": [
                {
                    "strategy": "BTC_trend",
                    "contribution_usd": 5.0,
                    "open": False,
                    "reason": "trend_exit",
                }
                for _ in range(legs)
            ],
        },
    }


@pytest.mark.parametrize("reconciliation", [None, 0.0001001])
def test_standalone_reconciliation_fails_closed(reconciliation: object) -> None:
    with pytest.raises(ValueError):
        summarize_standalone_report(
            _valid_trend_report(reconciliation=reconciliation),
            only_strategy_leg="BTC_TREND",
        )


def test_small_reconciliation_passes_and_start_count_must_match_episodes() -> None:
    summary = summarize_standalone_report(
        _valid_trend_report(reconciliation=0.00005),
        only_strategy_leg="BTC_TREND",
    )
    assert summary["attribution_reconciliation_error_usd"] == 0.00005
    with pytest.raises(ValueError):
        summarize_standalone_report(
            _valid_trend_report(reconciliation=0.0, starts=2, legs=1),
            only_strategy_leg="BTC_TREND",
        )


def test_standalone_trend_lifecycle_violations_fail_closed() -> None:
    with pytest.raises(ValueError):
        summarize_standalone_report(
            _valid_trend_report(lifecycle_violations=1),
            only_strategy_leg="BTC_TREND",
        )
