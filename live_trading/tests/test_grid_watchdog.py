"""The out-of-process watchdog: what it decides, and what it is allowed to do.

The engine's protection for neutral grid inventory is an in-process risk check,
and `docs/EXECUTION_SAFETY.md` records why no exchange-side grid stop is
synthesized instead.  That check dies with the process, so this module owns the
second process: it reads liveness from outside, and — only when the engine is
provably gone — cancels and flattens reduce-only, then latches.

These tests hold the boundary, not the plumbing:

* a decision to touch an account requires a *readable* state file that says
  ``dry_run: false``, a tracked leg, and an owner that is provably gone (or a
  heartbeat far past the hard threshold with explicit opt-in);
* a trend leg that still has its native venue stop is left alone, because
  replacing a stop the position was built around is not protection;
* every protection ends in a latch, and the latch is what stops a revived
  process from resuming entries.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from live_trading import deployment, watchdog
from live_trading.state import save_state
from live_trading.watchdog import (
    GridWatchdog,
    StateSnapshot,
    WatchdogPolicy,
    clear_watchdog_latch,
    decide_watchdog_action,
    heartbeat_age_seconds,
    latch_engine_state_file,
    lock_owner_status,
    protective_stop_visible,
    read_state_snapshot,
    watchdog_latch_reason,
    write_watchdog_latch,
)

NOW = datetime(2026, 9, 17, 12, 0, tzinfo=timezone.utc)


def state_payload(**overrides):
    payload = {
        "grid_leg": {"coin": "ETH"},
        "trend_leg": None,
        "pending_trend_entry": None,
        "dry_run": False,
        "pid": os.getpid(),
        "heartbeat_utc": NOW.isoformat(),
    }
    payload.update(overrides)
    return payload


def write_state(path: Path, **overrides) -> StateSnapshot:
    path.write_text(json.dumps(state_payload(**overrides)), encoding="utf-8")
    return read_state_snapshot(path)


class FakeExecution:
    """Records every mutation; nothing here can touch an exchange."""

    def __init__(self, *, positions=None, orders=None, cancel_ok=True, flat_ok=True):
        self.positions = positions or {}
        self.orders = orders or {}
        self.cancel_ok = cancel_ok
        self.flat_ok = flat_ok
        self.cancelled: list[str] = []
        self.flattened: list[str] = []
        self.connect_calls: list[bool] = []
        self.raise_on_cancel = False
        self.raise_on_orders = False

    def connect(self, set_leverage: bool = False) -> None:
        self.connect_calls.append(set_leverage)

    def get_positions(self):
        return self.positions

    def get_open_orders(self):
        return {coin: list(orders) for coin, orders in self.orders.items()}

    def get_open_orders_for(self, coin):
        if self.raise_on_orders:
            raise RuntimeError("book unavailable")
        return list(self.orders.get(coin, []))

    def cancel_and_confirm_open_orders(self, coin, **kwargs):
        if self.raise_on_cancel:
            raise RuntimeError("cancel failed")
        self.cancelled.append(coin)
        return self.cancel_ok

    def flatten_position(self, coin):
        self.flattened.append(coin)
        return self.flat_ok


class FakeNotifier:
    def __init__(self):
        self.events: list[tuple[str, str, str]] = []

    def error(self, tag, message):
        self.events.append(("error", tag, message))

    def event(self, tag, message):
        self.events.append(("event", tag, message))


class FakeLogger:
    """StructuredLogger's shape: an event kind plus free-form fields."""

    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def event(self, kind, **data):
        self.events.append((kind, data))


def build_engine_for_entry_check(execution):
    """A LiveEngine without __init__: only what `_entry_is_safe` touches."""
    from live_trading.engine import LiveEngine

    engine = LiveEngine.__new__(LiveEngine)
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.grid_leg = None
    engine.trend_leg = None
    engine.logger = FakeLogger()
    engine.notifier = FakeNotifier()
    engine.execution = execution
    return engine


class TestDeploymentIdentity:
    def test_the_identity_records_a_digest_but_never_the_configuration(self, tmp_path: Path):
        secret = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=SUPERSECRET"
        config = tmp_path / "live_config.json"
        config.write_text(json.dumps({"runtime": {"wechat_webhook": secret}}), encoding="utf-8")

        import hashlib

        identity = deployment.deployment_identity(config)
        assert identity["config_file"] == "live_config.json"
        assert identity["config_sha256"] == hashlib.sha256(config.read_bytes()).hexdigest()
        assert identity["pid"] == os.getpid()
        datetime.fromisoformat(identity["started_utc"])
        assert secret not in json.dumps(identity)

    def test_a_missing_config_is_reported_as_missing_not_as_an_error(self, tmp_path: Path):
        identity = deployment.deployment_identity(tmp_path / "absent.json")
        assert identity["config_sha256"] == "missing"

    def test_an_unreadable_config_path_does_not_raise(self, tmp_path: Path):
        assert deployment.file_sha256(tmp_path) == "missing"

    def test_git_identity_degrades_to_unknown_instead_of_failing_a_start(self):
        deployment.reset_git_cache()
        with patch.object(deployment.subprocess, "run", side_effect=FileNotFoundError("no git")):
            assert deployment.git_sha() == "unknown"
            assert deployment.git_dirty() is None
        deployment.reset_git_cache()

    def test_a_failing_git_command_is_unknown_not_dirty(self):
        deployment.reset_git_cache()
        completed = type("Completed", (), {"returncode": 128, "stdout": "", "stderr": "boom"})()
        with patch.object(deployment.subprocess, "run", return_value=completed):
            assert deployment.git_sha() == "unknown"
            assert deployment.git_dirty() is None
        deployment.reset_git_cache()

    def test_the_git_probe_runs_once_per_process(self):
        deployment.reset_git_cache()
        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(list(args))
            return type("Completed", (), {"returncode": 0, "stdout": "abc123\n", "stderr": ""})()

        with patch.object(deployment.subprocess, "run", side_effect=fake_run):
            for _ in range(5):
                deployment.deployment_identity()
        deployment.reset_git_cache()
        assert len(calls) == 2, "one rev-parse and one status, however many engines start"


class TestStateHeartbeat:
    def test_saving_state_writes_a_wall_clock_heartbeat_pid_and_identity(self, tmp_path: Path):
        from live_trading.engine import LiveEngine

        engine = LiveEngine.__new__(LiveEngine)
        engine.grid_leg = None
        engine.trend_leg = None
        engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
        engine.trend_signal_cache = {}
        engine.last_trend_stop_utc = {}
        engine.last_grid_stop = {}
        engine.pending_decisions = {}
        engine.last_eval_utc = NOW
        engine.last_monitor = {}
        engine.account_safety_latched = False
        engine.account_safety_reason = ""
        engine.pending_trend_entry = None
        engine.dry_run = True
        engine.deployment = {"git_sha": "abc123"}

        path = tmp_path / "live_state.json"
        save_state(engine, str(path))
        payload = json.loads(path.read_text(encoding="utf-8"))

        assert payload["pid"] == os.getpid()
        assert payload["dry_run"] is True
        assert payload["deployment"] == {"git_sha": "abc123"}
        written = datetime.fromisoformat(payload["heartbeat_utc"])
        age = (datetime.now(timezone.utc) - written).total_seconds()
        assert 0 <= age < 60, "the heartbeat is wall clock, not the simulated cursor"
        # `last_eval_utc` is a decision cursor and must stay what it was.
        assert payload["last_eval_utc"] == NOW.isoformat()

    def test_an_engine_without_an_identity_writes_null_not_a_guess(self, tmp_path: Path):
        from live_trading.engine import LiveEngine

        engine = LiveEngine.__new__(LiveEngine)
        engine.grid_leg = None
        engine.trend_leg = None
        engine.grid_signal_cache = {}
        engine.trend_signal_cache = {}
        engine.last_trend_stop_utc = {}
        engine.last_grid_stop = {}
        engine.pending_decisions = {}
        engine.last_eval_utc = NOW
        engine.pending_trend_entry = None
        path = tmp_path / "live_state.json"
        save_state(engine, str(path))
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["deployment"] is None
        assert payload["dry_run"] is True, "unknown dry_run must default to the safe value"


class TestHeartbeatAge:
    def test_the_age_comes_from_the_recorded_heartbeat(self, tmp_path: Path):
        snapshot = write_state(tmp_path / "live_state.json")
        assert heartbeat_age_seconds(snapshot, now=NOW + timedelta(seconds=90)) == pytest.approx(90.0)

    def test_a_clock_step_backwards_reports_zero_not_a_negative_age(self, tmp_path: Path):
        snapshot = write_state(tmp_path / "live_state.json")
        assert heartbeat_age_seconds(snapshot, now=NOW - timedelta(hours=1)) == 0.0

    def test_an_older_state_file_falls_back_to_the_file_mtime(self, tmp_path: Path):
        path = tmp_path / "live_state.json"
        payload = state_payload()
        payload.pop("heartbeat_utc")
        path.write_text(json.dumps(payload), encoding="utf-8")
        old = (NOW - timedelta(hours=2)).timestamp()
        os.utime(path, (old, old))
        age = heartbeat_age_seconds(read_state_snapshot(path), now=NOW)
        assert age == pytest.approx(2 * 3600, abs=5)

    def test_an_unreadable_snapshot_has_no_age(self, tmp_path: Path):
        snapshot = read_state_snapshot(tmp_path / "absent.json")
        assert snapshot.error == "state_file_missing"
        assert heartbeat_age_seconds(snapshot, now=NOW) is None

    def test_a_corrupt_state_file_is_an_error_not_an_empty_state(self, tmp_path: Path):
        path = tmp_path / "live_state.json"
        path.write_text("{not json", encoding="utf-8")
        assert read_state_snapshot(path).error.startswith("state_file_unreadable")

    def test_a_json_scalar_is_not_a_state(self, tmp_path: Path):
        path = tmp_path / "live_state.json"
        path.write_text("[1, 2]", encoding="utf-8")
        assert read_state_snapshot(path).error == "state_file_not_an_object"


class TestLockOwnerStatus:
    def test_a_missing_lock_means_no_owner(self, tmp_path: Path):
        assert lock_owner_status(tmp_path / "live_trading.lock") == "missing"

    def test_the_current_process_is_a_live_owner(self, tmp_path: Path):
        lock = tmp_path / "live_trading.lock"
        lock.write_text(str(os.getpid()), encoding="utf-8")
        assert lock_owner_status(lock) == "alive"

    def test_a_dead_pid_is_a_dead_owner(self, tmp_path: Path):
        lock = tmp_path / "live_trading.lock"
        lock.write_text("424242", encoding="utf-8")
        with patch.object(watchdog.process_lock, "pid_is_running", return_value=False):
            assert lock_owner_status(lock) == "dead"

    def test_an_unreadable_lock_fails_closed_as_alive(self, tmp_path: Path):
        lock = tmp_path / "live_trading.lock"
        lock.write_text("", encoding="utf-8")
        assert lock_owner_status(lock) == "alive"
        lock.write_text("not-a-pid", encoding="utf-8")
        assert lock_owner_status(lock) == "alive"


class TestDecisionLadder:
    def decide(self, snapshot, *, lock="dead", age=10.0, policy=None):
        return decide_watchdog_action(
            snapshot, lock_status=lock, heartbeat_age=age, policy=policy
        )

    def test_a_gone_owner_with_a_grid_leg_requires_protection(self, tmp_path: Path):
        decision = self.decide(write_state(tmp_path / "s.json"))
        assert (decision.action, decision.reason) == ("protect", "owner_gone")
        assert decision.detail["legs"] == {"grid": "ETH"}

    def test_a_gone_owner_protects_even_with_a_fresh_heartbeat(self, tmp_path: Path):
        """A process that died one second ago is not managing anything."""
        decision = self.decide(write_state(tmp_path / "s.json"), age=1.0)
        assert decision.action == "protect"

    def test_a_fresh_heartbeat_with_a_live_owner_is_normal(self, tmp_path: Path):
        decision = self.decide(write_state(tmp_path / "s.json"), lock="alive", age=42.0)
        assert (decision.action, decision.reason) == ("ok", "heartbeat_fresh")

    def test_an_unreadable_state_only_alerts(self, tmp_path: Path):
        decision = self.decide(read_state_snapshot(tmp_path / "absent.json"), age=None)
        assert (decision.action, decision.reason) == ("alert", "state_unreadable")

    def test_a_dry_run_state_is_never_grounds_to_touch_an_account(self, tmp_path: Path):
        decision = self.decide(write_state(tmp_path / "s.json", dry_run=True))
        assert (decision.action, decision.reason) == ("alert", "state_dry_run_or_unknown")

    def test_an_absent_dry_run_flag_is_unknown_and_unknown_is_not_permission(self, tmp_path: Path):
        payload = state_payload()
        payload.pop("dry_run")
        path = tmp_path / "s.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        decision = self.decide(read_state_snapshot(path))
        assert (decision.action, decision.reason) == ("alert", "state_dry_run_or_unknown")

    def test_no_tracked_leg_is_ok_however_old_the_file_is(self, tmp_path: Path):
        decision = self.decide(
            write_state(tmp_path / "s.json", grid_leg=None, trend_leg=None), age=10**6
        )
        assert (decision.action, decision.reason) == ("ok", "no_tracked_leg")

    def test_a_pending_trend_entry_counts_as_an_open_leg(self, tmp_path: Path):
        decision = self.decide(
            write_state(
                tmp_path / "s.json",
                grid_leg=None,
                pending_trend_entry={"coin": "BTC", "side": 1},
            )
        )
        assert decision.action == "protect"
        assert decision.detail["legs"] == {"trend_pending": "BTC"}

    def test_a_stale_heartbeat_with_a_live_owner_alerts_rather_than_acts(self, tmp_path: Path):
        decision = self.decide(write_state(tmp_path / "s.json"), lock="alive", age=1200.0)
        assert (decision.action, decision.reason) == ("alert", "heartbeat_stale_owner_alive")

    def test_a_hard_stale_heartbeat_still_alerts_until_the_operator_opts_in(self, tmp_path: Path):
        snapshot = write_state(tmp_path / "s.json")
        decision = self.decide(snapshot, lock="alive", age=7200.0)
        assert (decision.action, decision.reason) == ("alert", "owner_alive_heartbeat_hard_stale")
        opted = self.decide(
            snapshot,
            lock="alive",
            age=7200.0,
            policy=WatchdogPolicy(act_when_owner_alive=True),
        )
        assert (opted.action, opted.reason) == ("protect", "heartbeat_hard_stale")

    def test_an_unknown_heartbeat_alert_only(self, tmp_path: Path):
        decision = self.decide(write_state(tmp_path / "s.json"), lock="alive", age=None)
        assert (decision.action, decision.reason) == ("alert", "heartbeat_unknown")

    def test_thresholds_must_be_ordered_and_non_negative(self):
        with pytest.raises(ValueError):
            WatchdogPolicy(stale_seconds=100.0, hard_stale_seconds=50.0)
        with pytest.raises(ValueError):
            WatchdogPolicy(stale_seconds=-1.0)


class TestLatch:
    def test_a_latch_round_trips_and_blocks_entries_until_it_is_cleared(self, tmp_path: Path):
        latch = tmp_path / "watchdog_latch.json"
        with patch("live_trading.engine.watchdog_latch_reason", lambda: watchdog_latch_reason(latch)):
            engine = build_engine_for_entry_check(FakeExecution())
            assert engine._entry_is_safe() is True

            write_watchdog_latch(
                reason="watchdog:owner_gone:grid_leg_unmanaged:ETH",
                detail={"coins": ["ETH"]},
                path=latch,
                now=NOW,
            )
            assert watchdog_latch_reason(latch).startswith("watchdog:")
            assert engine._entry_is_safe() is False, "the latch must block a revived engine"

            cleared, detail = clear_watchdog_latch(
                execution=None, state_path=tmp_path / "s.json", latch_path=latch
            )
            assert (cleared, detail) == (True, "cleared_after_clean_exchange_check")
            assert watchdog_latch_reason(latch) == ""
            assert engine._entry_is_safe() is True

    def test_a_corrupt_latch_reads_as_latched(self, tmp_path: Path):
        latch = tmp_path / "watchdog_latch.json"
        latch.write_text("{oops", encoding="utf-8")
        assert watchdog_latch_reason(latch) == "watchdog_latch_corrupt"

    def test_an_unlatched_payload_is_not_a_latch(self, tmp_path: Path):
        latch = tmp_path / "watchdog_latch.json"
        latch.write_text(json.dumps({"latched": False}), encoding="utf-8")
        assert watchdog_latch_reason(latch) == ""

    def test_a_missing_latch_file_means_clear(self, tmp_path: Path):
        assert watchdog_latch_reason(tmp_path / "absent.json") == ""

    def test_clearing_refuses_while_the_position_is_still_open(self, tmp_path: Path):
        latch = tmp_path / "watchdog_latch.json"
        write_watchdog_latch(reason="r", detail={"coins": ["ETH"]}, path=latch)
        execution = FakeExecution(positions={"ETH": {"quantity": 1.5}})
        cleared, detail = clear_watchdog_latch(
            execution=execution, state_path=tmp_path / "s.json", latch_path=latch
        )
        assert (cleared, detail) == (False, "position_still_open:ETH")
        assert watchdog_latch_reason(latch) == "r"

    def test_clearing_refuses_while_orders_are_still_open(self, tmp_path: Path):
        latch = tmp_path / "watchdog_latch.json"
        write_watchdog_latch(reason="r", detail={"coins": ["ETH"]}, path=latch)
        execution = FakeExecution(orders={"ETH": [{"clOrdID": "livegrid-ETH-1"}]})
        cleared, detail = clear_watchdog_latch(
            execution=execution, state_path=tmp_path / "s.json", latch_path=latch
        )
        assert (cleared, detail) == (False, "orders_still_open:ETH")

    def test_clearing_an_unreadable_exchange_read_fails_closed(self, tmp_path: Path):
        latch = tmp_path / "watchdog_latch.json"
        write_watchdog_latch(reason="r", detail={"coins": ["ETH"]}, path=latch)

        class Broken(FakeExecution):
            def get_positions(self):
                raise RuntimeError("offline")

        cleared, detail = clear_watchdog_latch(
            execution=Broken(), state_path=tmp_path / "s.json", latch_path=latch
        )
        assert cleared is False
        assert detail.startswith("exchange_state_unavailable")

    def test_clearing_also_releases_the_engines_own_latch_when_the_watchdog_set_it(
        self, tmp_path: Path
    ):
        state = tmp_path / "live_state.json"
        payload = state_payload(account_safety_latched=True, account_safety_reason="watchdog:x")
        state.write_text(json.dumps(payload), encoding="utf-8")
        latch = tmp_path / "watchdog_latch.json"
        write_watchdog_latch(reason="watchdog:x", detail={"coins": []}, path=latch)

        cleared, _ = clear_watchdog_latch(execution=None, state_path=state, latch_path=latch)
        assert cleared is True
        written = json.loads(state.read_text(encoding="utf-8"))
        assert written["account_safety_latched"] is False
        assert written["account_safety_reason"] == ""
        assert written["grid_leg"] == {"coin": "ETH"}, "unrelated state must survive"

    def test_clearing_leaves_an_engines_own_unrelated_latch_alone(self, tmp_path: Path):
        state = tmp_path / "live_state.json"
        payload = state_payload(
            account_safety_latched=True, account_safety_reason="unmanaged position: SOL"
        )
        state.write_text(json.dumps(payload), encoding="utf-8")
        latch = tmp_path / "watchdog_latch.json"
        write_watchdog_latch(reason="watchdog:x", detail={"coins": []}, path=latch)

        cleared, _ = clear_watchdog_latch(execution=None, state_path=state, latch_path=latch)
        assert cleared is True
        written = json.loads(state.read_text(encoding="utf-8"))
        assert written["account_safety_latched"] is True
        assert written["account_safety_reason"] == "unmanaged position: SOL"

    def test_latching_the_state_file_never_invents_a_file_that_is_not_there(self, tmp_path: Path):
        assert latch_engine_state_file(tmp_path / "absent.json", reason="r") is False


class TestProtectiveStop:
    def test_a_native_stop_is_recognised_by_its_identity(self):
        assert protective_stop_visible([{"clOrdID": "wkg-sl-ETH-1-ab"}]) is True
        assert protective_stop_visible([{"clOrdID": "livegrid-ETH-1"}]) is False
        assert protective_stop_visible([]) is False


class TestProtection:
    def watchdog(self, tmp_path: Path, execution, *, mutate=True, notifier=None):
        return GridWatchdog(
            execution=execution,
            state_path=tmp_path / "live_state.json",
            lock_path=tmp_path / "live_trading.lock",
            latch_path=tmp_path / "watchdog_latch.json",
            notifier=notifier,
            mutate=mutate,
        )

    def test_a_gone_owner_with_a_grid_leg_is_cancelled_flattened_and_latched(self, tmp_path: Path):
        write_state(tmp_path / "live_state.json")
        execution = FakeExecution()
        notifier = FakeNotifier()
        result = self.watchdog(tmp_path, execution, notifier=notifier).run_once(now=NOW)

        assert result["action"] == "protect" and result["acted"] is True
        assert execution.cancelled == ["ETH"]
        assert execution.flattened == ["ETH"]
        assert result["protection_confirmed"] is True
        assert result["engine_state_latched"] is True
        assert watchdog_latch_reason(tmp_path / "watchdog_latch.json").startswith(
            "watchdog:owner_gone"
        )
        assert notifier.events and notifier.events[0][0] == "error"

    def test_the_engine_state_file_is_latched_with_the_watchdog_reason(self, tmp_path: Path):
        write_state(tmp_path / "live_state.json")
        self.watchdog(tmp_path, FakeExecution()).run_once(now=NOW)
        written = json.loads((tmp_path / "live_state.json").read_text(encoding="utf-8"))
        assert written["account_safety_latched"] is True
        assert written["account_safety_reason"].startswith("watchdog:owner_gone")
        assert written["grid_leg"] == {"coin": "ETH"}
        datetime.fromisoformat(written["watchdog_latched_at"])

    def test_without_permission_to_mutate_nothing_is_touched(self, tmp_path: Path):
        write_state(tmp_path / "live_state.json")
        execution = FakeExecution()
        result = self.watchdog(tmp_path, execution, mutate=False).run_once(now=NOW)
        assert result["action"] == "protect"
        assert result["would_act"] is True
        assert result["acted"] is False
        assert execution.cancelled == [] and execution.flattened == []
        assert watchdog_latch_reason(tmp_path / "watchdog_latch.json") == ""

    def test_a_trend_leg_that_still_has_a_venue_stop_is_left_alone(self, tmp_path: Path):
        write_state(
            tmp_path / "live_state.json",
            grid_leg=None,
            trend_leg={"coin": "BTC", "side": 1},
        )
        execution = FakeExecution(orders={"BTC": [{"clOrdID": "wkg-sl-BTC-1-ab"}]})
        notifier = FakeNotifier()
        result = self.watchdog(tmp_path, execution, notifier=notifier).run_once(now=NOW)

        assert result["acted"] is True
        assert execution.cancelled == [] and execution.flattened == []
        assert result["latch_reason"] == "", "a protected position is not an abandoned account"
        assert watchdog_latch_reason(tmp_path / "watchdog_latch.json") == ""
        assert [event[0] for event in notifier.events] == ["event"]

    def test_a_trend_leg_without_a_stop_is_flattened_and_latched(self, tmp_path: Path):
        write_state(
            tmp_path / "live_state.json",
            grid_leg=None,
            trend_leg={"coin": "BTC", "side": 1},
        )
        execution = FakeExecution(orders={"BTC": [{"clOrdID": "wkg-tp-BTC-1"}]})
        result = self.watchdog(tmp_path, execution).run_once(now=NOW)

        assert execution.cancelled == ["BTC"] and execution.flattened == ["BTC"]
        assert "trend_unprotected:BTC" in result["latch_reason"]

    def test_an_unreadable_order_book_latches_instead_of_assuming_protection(self, tmp_path: Path):
        write_state(
            tmp_path / "live_state.json",
            grid_leg=None,
            trend_leg={"coin": "BTC", "side": 1},
        )
        execution = FakeExecution()
        execution.raise_on_orders = True
        result = self.watchdog(tmp_path, execution).run_once(now=NOW)

        assert execution.flattened == []
        assert "trend_stop_unverified:BTC" in result["latch_reason"]
        assert result["protection_confirmed"] is False

    def test_a_failed_protection_is_reported_and_does_not_crash_the_watchdog(self, tmp_path: Path):
        write_state(tmp_path / "live_state.json")
        execution = FakeExecution()
        execution.raise_on_cancel = True
        notifier = FakeNotifier()
        result = self.watchdog(tmp_path, execution, notifier=notifier).run_once(now=NOW)

        assert result["acted"] is False
        assert result["action_error"].startswith("RuntimeError")
        assert [event[1] for event in notifier.events] == ["watchdog_action_failed"]
        assert watchdog_latch_reason(tmp_path / "watchdog_latch.json") == ""

    def test_an_unconfirmed_cancellation_is_latched_as_unconfirmed(self, tmp_path: Path):
        write_state(tmp_path / "live_state.json")
        execution = FakeExecution(cancel_ok=False)
        result = self.watchdog(tmp_path, execution).run_once(now=NOW)

        assert result["acted"] is True
        assert result["protection_confirmed"] is False
        assert "grid_leg_unmanaged:ETH" in result["latch_reason"]

    def test_repeated_alerts_are_deduplicated_but_protection_always_speaks(self, tmp_path: Path):
        path = tmp_path / "live_state.json"
        write_state(path)
        (tmp_path / "live_trading.lock").write_text(str(os.getpid()), encoding="utf-8")
        notifier = FakeNotifier()
        watcher = self.watchdog(tmp_path, FakeExecution(), notifier=notifier)

        watcher.policy = WatchdogPolicy(stale_seconds=1.0, hard_stale_seconds=10**6)
        for _ in range(3):
            watcher.run_once(now=NOW + timedelta(seconds=60))
        assert len(notifier.events) == 1, "one alert per finding, not one per loop"

        watcher.policy = WatchdogPolicy(stale_seconds=1.0, hard_stale_seconds=10**6)
        (tmp_path / "live_trading.lock").unlink()
        watcher.run_once(now=NOW + timedelta(seconds=120))
        assert len(notifier.events) == 2
        assert notifier.events[-1][1] == "watchdog_flat"


class TestRunnerCli:
    def test_clearing_the_latch_requires_live(self, capsys):
        from live_trading import run_watchdog

        assert run_watchdog.main(["--clear-latch"]) == 2
        assert "--live" in capsys.readouterr().err

    def test_live_and_status_cannot_be_combined(self, capsys):
        from live_trading import run_watchdog

        assert run_watchdog.main(["--live", "--status"]) == 2
        assert "只读" in capsys.readouterr().err

    def test_an_impossible_threshold_pair_is_rejected(self, capsys):
        from live_trading import run_watchdog

        assert run_watchdog.main(["--stale-seconds", "100", "--hard-stale-seconds", "10"]) == 2
        assert "--hard-stale-seconds" in capsys.readouterr().err

    def test_clearing_cannot_run_as_a_loop(self, capsys):
        from live_trading import run_watchdog

        assert run_watchdog.main(["--clear-latch", "--live", "--loop"]) == 2


class TestIndependentProtectionCheck:
    """A live engine can still be missing its grid stop; a second pair of eyes.

    The owner's requirement is that a *protection failure* be independently
    detectable, not just reported by the process that owns the protection. These
    tests hold the two halves of that: the finding is made from an independent
    read, and it never turns into this process touching the account.
    """

    def watcher(self, tmp_path, execution, *, mutate=True, notifier=None):
        return GridWatchdog(
            execution=execution,
            state_path=tmp_path / "live_state.json",
            lock_path=tmp_path / "live_trading.lock",
            latch_path=tmp_path / "watchdog_latch.json",
            notifier=notifier,
            mutate=mutate,
        )

    def live_grid_state(self, tmp_path, **overrides):
        return write_state(tmp_path / "live_state.json", **overrides)

    def running_owner(self, tmp_path):
        (tmp_path / "live_trading.lock").write_text(str(os.getpid()), encoding="utf-8")

    def test_a_monitored_grid_without_a_venue_stop_is_reported(self, tmp_path):
        self.live_grid_state(
            tmp_path, grid_leg={"coin": "ETH", "stop_identity": "wkg-gs-ETH-1"}
        )
        self.running_owner(tmp_path)
        execution = FakeExecution(positions={"ETH": {"quantity": 5.0}})
        notifier = FakeNotifier()

        result = self.watcher(tmp_path, execution, notifier=notifier).run_once(now=NOW)

        assert result["action"] == "ok", "the engine is alive; nothing is touched"
        assert result["protection_alert"] is True
        assert result["live_protection"]["reason"] == "grid_stop_missing"
        assert result["live_protection"]["inventory"] == 5.0
        assert [event[1] for event in notifier.events] == ["watchdog_grid_stop_missing"]
        assert execution.cancelled == [] and execution.flattened == []

    def test_a_monitored_grid_with_its_stop_is_not_reported(self, tmp_path):
        self.live_grid_state(
            tmp_path, grid_leg={"coin": "ETH", "stop_identity": "wkg-gs-ETH-1"}
        )
        self.running_owner(tmp_path)
        execution = FakeExecution(
            positions={"ETH": {"quantity": 5.0}},
            orders={"ETH": [{"clOrdID": "wkg-gs-ETH-1", "reduce_only": True}]},
        )
        notifier = FakeNotifier()

        result = self.watcher(tmp_path, execution, notifier=notifier).run_once(now=NOW)

        assert result["live_protection"]["reason"] == "grid_stop_present"
        assert "protection_alert" not in result
        assert notifier.events == []

    def test_a_flat_grid_needs_no_stop(self, tmp_path):
        self.live_grid_state(tmp_path, grid_leg={"coin": "ETH"})
        self.running_owner(tmp_path)
        execution = FakeExecution(positions={"ETH": {"quantity": 0.0}})

        result = self.watcher(tmp_path, execution).run_once(now=NOW)

        assert "live_protection" not in result

    def test_an_unreadable_book_is_unprotected_not_assumed_fine(self, tmp_path):
        self.live_grid_state(tmp_path, grid_leg={"coin": "ETH"})
        self.running_owner(tmp_path)
        execution = FakeExecution(positions={"ETH": {"quantity": 5.0}})
        execution.raise_on_orders = True
        notifier = FakeNotifier()

        result = self.watcher(tmp_path, execution, notifier=notifier).run_once(now=NOW)

        assert result["live_protection"]["reason"] == "grid_protection_unreadable"
        assert result["protection_alert"] is True

    def test_the_check_never_runs_without_a_connection(self, tmp_path):
        self.live_grid_state(tmp_path, grid_leg={"coin": "ETH"})
        self.running_owner(tmp_path)

        result = self.watcher(tmp_path, None, mutate=False).run_once(now=NOW)

        assert "live_protection" not in result, "status mode must not connect"

    def test_the_finding_is_deduplicated_across_loops(self, tmp_path):
        self.live_grid_state(tmp_path, grid_leg={"coin": "ETH"})
        self.running_owner(tmp_path)
        execution = FakeExecution(positions={"ETH": {"quantity": 5.0}})
        notifier = FakeNotifier()
        watcher = self.watcher(tmp_path, execution, notifier=notifier)

        watcher.run_once(now=NOW)
        watcher.run_once(now=NOW)
        watcher.run_once(now=NOW)

        assert len(notifier.events) == 1, "one alert per finding, not one per loop"
