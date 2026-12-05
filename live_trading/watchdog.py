"""Out-of-process protection for an abandoned account.

`docs/EXECUTION_SAFETY.md` records *why* the controller deliberately does not
synthesize an exchange-side catastrophic stop for neutral grid inventory: a
grid's quantity and direction change as its orders fill, so a standing stop can
be stale, invalid when placed, or open the opposite position.  The protection
it exposes instead is an in-process, low-frequency risk check.  That check dies
with the process.

This module is the missing second process.  It owns no strategy state and never
opens a position; it answers exactly two questions from outside the engine:

1. **Is the engine still there?**  Liveness is decided from the trading PID-file
   lock (authoritative: the engine creates it before it can mutate anything and
   removes it on a clean exit) cross-checked against the wall-clock heartbeat
   the engine writes into its state file on every tick.
2. **If not, is anything left unprotected?**  A tracked grid leg is unprotected
   by construction, so it is cancelled and flattened reduce-only.  A tracked
   trend leg is expected to keep its native `wkg-sl-*` venue stop, so it is left
   alone when a stop is visible and flattened only when none is.

Acting is always reduce-only and always ends in a latch: the account is
considered abandoned and no new entry may happen until an operator has looked
at it.  Two independent latch records are written, because the engine's
in-memory flag cannot be trusted to survive a process that died holding it:

* `output/watchdog_latch.json` — read by every entry attempt, so it also binds
  an engine that is still alive but stuck and later revives;
* the `account_safety_latched` field of the state file — read by `load_state`
  at startup, so a restart cannot silently clear what the watchdog decided.

Nothing here imports the engine: this module must stay loadable (and testable)
independently of the code it is meant to outlive.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from weekend_grid_bot import process_lock

from .instance_lock import AccountControl, acquire_account_control
from .state import DEFAULT_PATH, _atomic_write_json


log = logging.getLogger("live_trading.watchdog")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LATCH_PATH = ROOT / "output" / "watchdog_latch.json"
DEFAULT_LOCK_NAME = "live_trading"
DRY_RUN_LOCK_NAME = "dry_run"
# The trend leg's own protective stop, and the grid's venue-side disaster stop.
STOP_ID_PREFIX = "wkg-sl-"
GRID_STOP_ID_PREFIX = "wkg-gs-"

# The engine rewrites its state every tick: 120 s while a leg is open, up to
# 300 s when idle.  The soft threshold is three idle ticks; the hard threshold
# is an order of magnitude beyond that, and is only reached by a process that is
# alive-but-stuck or gone without releasing its lock.
DEFAULT_STALE_SECONDS = 900.0
DEFAULT_HARD_STALE_SECONDS = 3600.0

ACTION_OK = "ok"
ACTION_ALERT = "alert"
ACTION_PROTECT = "protect"


def lock_path_for(name: str) -> Path:
    return ROOT / "output" / f"{name}.lock"


@dataclass(frozen=True)
class WatchdogPolicy:
    """When the watchdog is allowed to conclude the engine is not managing.

    ``act_when_owner_alive`` is off by default on purpose.  A live process that
    has merely stopped writing its heartbeat may still hold exchange state, and
    two writers on the same orders is its own hazard, so the default is to alert
    and leave the decision to an operator.
    """

    stale_seconds: float = DEFAULT_STALE_SECONDS
    hard_stale_seconds: float = DEFAULT_HARD_STALE_SECONDS
    act_when_owner_alive: bool = False

    def __post_init__(self) -> None:
        if self.stale_seconds < 0 or self.hard_stale_seconds < 0:
            raise ValueError("watchdog thresholds must not be negative")
        if self.hard_stale_seconds < self.stale_seconds:
            raise ValueError("hard_stale_seconds must be >= stale_seconds")


@dataclass(frozen=True)
class WatchdogDecision:
    action: str
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"action": self.action, "reason": self.reason, "detail": dict(self.detail)}


@dataclass(frozen=True)
class StateSnapshot:
    path: Path
    data: dict[str, Any] | None
    error: str | None


def read_state_snapshot(path: str | os.PathLike[str] = DEFAULT_PATH) -> StateSnapshot:
    """Read the engine's state file as untrusted input."""
    state_path = Path(path)
    if not state_path.is_file():
        return StateSnapshot(state_path, None, "state_file_missing")
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return StateSnapshot(state_path, None, f"state_file_unreadable:{type(exc).__name__}")
    if not isinstance(data, dict):
        return StateSnapshot(state_path, None, "state_file_not_an_object")
    return StateSnapshot(state_path, data, None)


def parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def heartbeat_age_seconds(
    snapshot: StateSnapshot,
    *,
    now: datetime | None = None,
) -> float | None:
    """Age of the engine's last completed tick, in seconds.

    The heartbeat the engine writes while saving state is preferred.  The file's
    modification time is a fallback for state written by an older build; a
    negative age (a clock step) is reported as zero rather than as a fault.
    """
    if snapshot.error is not None or snapshot.data is None:
        return None
    moment = now or datetime.now(timezone.utc)
    written = parse_utc(snapshot.data.get("heartbeat_utc"))
    if written is None:
        try:
            written = datetime.fromtimestamp(snapshot.path.stat().st_mtime, tz=timezone.utc)
        except OSError:
            return None
    return max(0.0, (moment - written).total_seconds())


def lock_owner_status(lock_path: str | os.PathLike[str]) -> str:
    """``alive``/``dead``/``missing`` for the engine's single-instance lock.

    An existing but unreadable or empty lock is reported as ``alive``: the
    same fail-closed convention the lock protocol itself uses, because an
    unknown owner must never be treated as permission to act.
    """
    path = Path(lock_path)
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "alive"
    if not raw:
        return "alive"
    try:
        pid = int(raw)
    except ValueError:
        return "alive"
    return "alive" if process_lock.pid_is_running(pid) else "dead"


def tracked_legs(state: dict[str, Any]) -> dict[str, str]:
    """Coins this state file claims an open leg for, keyed by leg name."""
    legs: dict[str, str] = {}
    for key, label in (("grid_leg", "grid"), ("trend_leg", "trend")):
        leg = state.get(key)
        if isinstance(leg, dict) and leg.get("coin"):
            legs[label] = str(leg["coin"])
    pending = state.get("pending_trend_entry")
    if isinstance(pending, dict) and pending.get("coin"):
        legs.setdefault("trend_pending", str(pending["coin"]))
    return legs


def decide_watchdog_action(
    snapshot: StateSnapshot,
    *,
    lock_status: str,
    heartbeat_age: float | None,
    policy: WatchdogPolicy | None = None,
) -> WatchdogDecision:
    """Decide whether the account is being managed, from outside the engine."""
    policy = policy or WatchdogPolicy()
    if snapshot.error is not None:
        return WatchdogDecision(
            ACTION_ALERT, "state_unreadable", {"error": snapshot.error, "lock": lock_status}
        )
    state = snapshot.data or {}
    # A dry-run engine cannot have placed an order, so a dry-run state file is
    # never grounds for touching an account.  An absent flag is unknown, and
    # unknown is not permission.
    if state.get("dry_run") is not False:
        return WatchdogDecision(
            ACTION_ALERT,
            "state_dry_run_or_unknown",
            {"dry_run": state.get("dry_run"), "lock": lock_status},
        )
    legs = tracked_legs(state)
    if not legs:
        return WatchdogDecision(
            ACTION_OK, "no_tracked_leg", {"lock": lock_status, "heartbeat_age": heartbeat_age}
        )
    detail = {
        "legs": legs,
        "lock": lock_status,
        "heartbeat_age": heartbeat_age,
        "owner_pid": state.get("pid"),
    }
    if lock_status in {"dead", "missing"}:
        return WatchdogDecision(ACTION_PROTECT, "owner_gone", detail)
    if heartbeat_age is None:
        return WatchdogDecision(ACTION_ALERT, "heartbeat_unknown", detail)
    if heartbeat_age >= policy.hard_stale_seconds:
        if policy.act_when_owner_alive:
            return WatchdogDecision(ACTION_PROTECT, "heartbeat_hard_stale", detail)
        return WatchdogDecision(ACTION_ALERT, "owner_alive_heartbeat_hard_stale", detail)
    if heartbeat_age >= policy.stale_seconds:
        return WatchdogDecision(ACTION_ALERT, "heartbeat_stale_owner_alive", detail)
    return WatchdogDecision(ACTION_OK, "heartbeat_fresh", detail)


def watchdog_latch_reason(path: str | os.PathLike[str] = DEFAULT_LATCH_PATH) -> str:
    """Reason new entries are blocked, or ``""`` when no latch is present.

    An unreadable latch file is reported as latched: a control file that cannot
    be inspected must not read as "clear".
    """
    latch = Path(path)
    try:
        raw = latch.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except OSError as exc:
        return f"watchdog_latch_unreadable:{type(exc).__name__}"
    try:
        data = json.loads(raw)
    except ValueError:
        return "watchdog_latch_corrupt"
    if not isinstance(data, dict) or not data.get("latched"):
        return ""
    return str(data.get("reason") or "watchdog_latched")


def read_watchdog_latch(path: str | os.PathLike[str] = DEFAULT_LATCH_PATH) -> dict[str, Any] | None:
    latch = Path(path)
    try:
        data = json.loads(latch.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_watchdog_latch(
    *,
    reason: str,
    detail: dict[str, Any],
    path: str | os.PathLike[str] = DEFAULT_LATCH_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    payload = {
        "latched": True,
        "reason": reason,
        "at": (now or datetime.now(timezone.utc)).isoformat(),
        "detail": detail,
    }
    _atomic_write_json(path, payload)
    return payload


def latch_engine_state_file(
    state_path: str | os.PathLike[str],
    *,
    reason: str,
    now: datetime | None = None,
) -> bool:
    """Set the engine's own safety latch in its state file.

    The engine treats this file as untrusted input, and reads the flag at
    startup, so this is what makes the watchdog's decision survive a restart.
    A state file that cannot be read is not rewritten.
    """
    snapshot = read_state_snapshot(state_path)
    if snapshot.error is not None or snapshot.data is None:
        return False
    data = dict(snapshot.data)
    data["account_safety_latched"] = True
    data["account_safety_reason"] = reason
    data["watchdog_latched_at"] = (now or datetime.now(timezone.utc)).isoformat()
    _atomic_write_json(state_path, data)
    return True


def clear_watchdog_latch(
    *,
    execution: Any | None = None,
    state_path: str | os.PathLike[str] = DEFAULT_PATH,
    latch_path: str | os.PathLike[str] = DEFAULT_LATCH_PATH,
) -> tuple[bool, str]:
    """Operator recovery: drop the latch only after a clean exchange read."""
    payload = read_watchdog_latch(latch_path)
    if payload is None:
        if watchdog_latch_reason(latch_path):
            return False, "latch_unreadable"
        return True, "no_latch"
    if not payload.get("latched"):
        return True, "no_latch"
    coins = sorted(set((payload.get("detail") or {}).get("coins") or []))
    if execution is not None and coins:
        try:
            positions = execution.get_positions()
            open_orders = execution.get_open_orders()
        except Exception as exc:  # noqa: BLE001 - recovery must fail closed
            return False, f"exchange_state_unavailable:{type(exc).__name__}:{exc}"
        for coin in coins:
            position = positions.get(coin) if isinstance(positions, dict) else None
            if position and abs(float(position.get("quantity") or 0.0)) > 1e-12:
                return False, f"position_still_open:{coin}"
            if isinstance(open_orders, dict) and open_orders.get(coin):
                return False, f"orders_still_open:{coin}"
    try:
        Path(latch_path).unlink(missing_ok=True)
    except OSError as exc:
        return False, f"latch_not_removable:{type(exc).__name__}"
    snapshot = read_state_snapshot(state_path)
    if snapshot.error is None and snapshot.data is not None:
        data = snapshot.data
        if str(data.get("account_safety_reason") or "").startswith("watchdog"):
            data = dict(data)
            data["account_safety_latched"] = False
            data["account_safety_reason"] = ""
            _atomic_write_json(state_path, data)
    return True, "cleared_after_clean_exchange_check"


def protective_stop_visible(orders: list[dict[str, Any]]) -> bool:
    """Whether a native trend stop is standing for this symbol.

    This is the same read the engine's own confirmation uses, but it checks
    existence only: side, quantity and trigger are not re-validated here.  A
    stop that exists but is wrong is therefore alerted, not acted on.
    """
    return any(
        str(order.get("clOrdID") or "").startswith(STOP_ID_PREFIX) for order in orders
    )


def grid_stop_visible(orders: list[dict[str, Any]]) -> bool:
    """Whether a venue-side grid disaster stop is standing for this symbol.

    Existence only, like `protective_stop_visible`: the engine's own
    `_grid_stop_matches` is what validates side, trigger and coverage, and this
    check exists so a *missing* stop is noticed by a second process.
    """
    return any(
        str(order.get("clOrdID") or "").startswith(GRID_STOP_ID_PREFIX)
        for order in orders
    )


class GridWatchdog:
    """The out-of-process half of grid catastrophic protection."""

    def __init__(
        self,
        *,
        execution: Any | None = None,
        state_path: str | os.PathLike[str] = DEFAULT_PATH,
        lock_path: str | os.PathLike[str] | None = None,
        latch_path: str | os.PathLike[str] = DEFAULT_LATCH_PATH,
        policy: WatchdogPolicy | None = None,
        notifier: Any | None = None,
        mutate: bool = False,
    ):
        self.execution = execution
        self.state_path = Path(state_path)
        self.lock_path = Path(lock_path) if lock_path is not None else lock_path_for(DEFAULT_LOCK_NAME)
        self.latch_path = Path(latch_path)
        self.policy = policy or WatchdogPolicy()
        self.notifier = notifier
        self.mutate = bool(mutate)
        # Alert de-duplication: a watchdog loop runs every few seconds and a
        # stuck process keeps producing the same finding.  Protection is never
        # de-duplicated; it happens once and latches.
        self._last_alert_reason: str | None = None
        self._last_protection_alert: str | None = None

    def verify_live_protection(self, snapshot: StateSnapshot) -> dict[str, Any] | None:
        """Independently check that open grid inventory still has its venue stop.

        This is the second, *live* check the owner asked for: "protection
        failure must be independently detectable". It needs the venue's position
        and book, so it only runs when a connection exists (`--live`), and it
        never mutates anything — a live engine owns the account, and a second
        writer racing it for the same orders is the hazard this whole module
        exists to avoid. The finding is reported; the engine's own latched state
        already blocks new sessions.
        """
        if self.execution is None or snapshot.error is not None or snapshot.data is None:
            return None
        state = snapshot.data
        if state.get("dry_run") is not False:
            return None
        leg = state.get("grid_leg")
        if not isinstance(leg, dict) or not leg.get("coin"):
            return None
        coin = str(leg["coin"])
        try:
            position = (self.execution.get_positions() or {}).get(coin) or {}
            quantity = float(position.get("quantity") or 0.0)
            orders = list(self.execution.get_open_orders_for(coin))
        except Exception as exc:  # noqa: BLE001 - unreadable is not "protected"
            return {
                "reason": "grid_protection_unreadable",
                "coin": coin,
                "error": f"{type(exc).__name__}: {exc}",
            }
        if abs(quantity) < 1e-12:
            return None
        stop_identity = leg.get("stop_identity")
        if grid_stop_visible(orders):
            return {
                "reason": "grid_stop_present",
                "coin": coin,
                "inventory": quantity,
                "stop_identity": stop_identity,
            }
        return {
            "reason": "grid_stop_missing",
            "coin": coin,
            "inventory": quantity,
            "stop_identity": stop_identity,
        }

    def inspect(self, *, now: datetime | None = None) -> tuple[WatchdogDecision, StateSnapshot]:
        snapshot = read_state_snapshot(self.state_path)
        decision = decide_watchdog_action(
            snapshot,
            lock_status=lock_owner_status(self.lock_path),
            heartbeat_age=heartbeat_age_seconds(snapshot, now=now),
            policy=self.policy,
        )
        return decision, snapshot

    def run_once(self, *, now: datetime | None = None) -> dict[str, Any]:
        decision, snapshot = self.inspect(now=now)
        result: dict[str, Any] = {
            "ts_utc": (now or datetime.now(timezone.utc)).isoformat(),
            "state_path": str(self.state_path),
            "lock_path": str(self.lock_path),
            "mutate": self.mutate,
            "acted": False,
            **decision.as_dict(),
        }
        if decision.action != ACTION_PROTECT:
            if decision.action == ACTION_ALERT:
                if decision.reason != self._last_alert_reason:
                    self._notify_error("watchdog_attention", decision)
                self._last_alert_reason = decision.reason
            else:
                self._last_alert_reason = None
            # A monitored engine can still be missing its grid stop (a signed
            # write that never landed, an operator cancel, a manual change).
            # That is worth a second, independent pair of eyes; it is never
            # grounds for this process to touch the account.
            protection = self.verify_live_protection(snapshot)
            if protection is not None:
                result["live_protection"] = protection
                if protection["reason"] in {
                    "grid_stop_missing",
                    "grid_protection_unreadable",
                }:
                    signature = f"{protection['reason']}:{protection['coin']}"
                    if signature != self._last_protection_alert:
                        self._notify_protection_alert(protection)
                    self._last_protection_alert = signature
                    result["protection_alert"] = True
                else:
                    self._last_protection_alert = None
            return result
        if not self.mutate:
            result["would_act"] = True
            return result
        if self.execution is None:
            result["action_error"] = "execution_unavailable"
            self._notify_error("watchdog_action_failed", decision, extra="execution_unavailable")
            return result
        try:
            outcome = self._protect(decision)
        except Exception as exc:  # noqa: BLE001 - a failed protection must be loud, not fatal
            log.exception("watchdog protection failed: %s", exc)
            result["action_error"] = f"{type(exc).__name__}: {exc}"
            self._notify_error("watchdog_action_failed", decision, extra=result["action_error"])
            return result
        result.update(outcome)
        result["acted"] = True
        return result

    def _notify_error(self, tag: str, decision: WatchdogDecision, extra: str = "") -> None:
        if self.notifier is None:
            return
        detail = json.dumps(decision.detail, ensure_ascii=False, default=str)
        message = f"watchdog {decision.reason}: {detail}"
        if extra:
            message = f"{message} ({extra})"
        try:
            self.notifier.error(tag, message)
        except Exception as exc:  # noqa: BLE001 - notification is not protection
            log.warning("watchdog notification failed: %s", exc)

    def _notify_protection_alert(self, protection: dict[str, Any]) -> None:
        if self.notifier is None:
            return
        detail = json.dumps(protection, ensure_ascii=False, default=str)
        try:
            self.notifier.error(
                "watchdog_grid_stop_missing",
                f"独立检查发现网格仓位缺少交易所侧灾难止损：{detail}（未做任何改动，"
                f"交易进程仍在运行；请看护并确认）",
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("watchdog notification failed: %s", exc)

    def _protect(self, decision: WatchdogDecision) -> dict[str, Any]:
        # Take the account before touching it (audit finding F06). Deciding from
        # an observation that the owner is gone is a race: a supervisor can
        # restart the trading process in the gap and both would write the same
        # account. Holding the account-control lock is what makes the second
        # writer impossible -- it is the same lock `run_live.py` must acquire to
        # start, so a restart simply fails until this process lets go.
        control = acquire_account_control(self.lock_path)
        if control is None:
            detail = {
                "reason": "account_control_unavailable",
                "lock": str(self.lock_path),
                "legs": decision.detail.get("legs") or {},
            }
            self.logger_event("watchdog_account_control_unavailable", detail)
            self._notify_control_unavailable(detail)
            return {"action_error": "account_control_unavailable", **detail}
        try:
            return self._protect_holding_account(decision)
        finally:
            control.release()

    def logger_event(self, kind: str, detail: dict[str, Any]) -> None:
        log.error("%s: %s", kind, json.dumps(detail, ensure_ascii=False, default=str))

    def _notify_control_unavailable(self, detail: dict[str, Any]) -> None:
        if self.notifier is None:
            return
        try:
            self.notifier.error(
                "watchdog_account_control_unavailable",
                "watchdog 判定需要保护，但无法取得账户控制权（另一个进程持有）；未做任何改动。"
                f"{json.dumps(detail, ensure_ascii=False, default=str)}",
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("watchdog notification failed: %s", exc)

    def _protect_holding_account(self, decision: WatchdogDecision) -> dict[str, Any]:
        legs: dict[str, str] = dict(decision.detail.get("legs") or {})
        outcome: dict[str, Any] = {
            "legs": {},
            "coins": sorted(set(legs.values())),
            "trend_stop_visible": None,
        }
        reason_bits: list[str] = []
        for label, coin in legs.items():
            if label == "grid":
                detail = self._protect_grid(coin)
            else:
                detail = self._protect_trend(label, coin)
            outcome["legs"][f"{label}:{coin}"] = detail
            if detail.get("notified_stop_visible"):
                outcome["trend_stop_visible"] = True
            if detail.get("latch_reason"):
                reason_bits.append(detail["latch_reason"])
        if reason_bits:
            reason = f"watchdog:{decision.reason}:{','.join(sorted(reason_bits))}"
            write_watchdog_latch(reason=reason, detail=outcome, path=self.latch_path)
            latched_state = latch_engine_state_file(self.state_path, reason=reason)
            outcome["latch_reason"] = reason
            outcome["engine_state_latched"] = latched_state
        else:
            outcome["latch_reason"] = ""
        outcome["protection_confirmed"] = all(
            bool(detail.get("confirmed")) for detail in outcome["legs"].values()
        )
        self._notify_protection(decision, outcome)
        return outcome

    def _protect_grid(self, coin: str) -> dict[str, Any]:
        cancelled = bool(self.execution.cancel_and_confirm_open_orders(coin))
        flat = bool(self.execution.flatten_position(coin))
        return {
            "orders_cancelled": cancelled,
            "position_flat": flat,
            "confirmed": cancelled and flat,
            "latch_reason": f"grid_leg_unmanaged:{coin}",
        }

    def _protect_trend(self, label: str, coin: str) -> dict[str, Any]:
        try:
            orders = list(self.execution.get_open_orders_for(coin))
        except Exception as exc:  # noqa: BLE001 - an unreadable book is not an empty book
            return {
                "orders_cancelled": None,
                "position_flat": None,
                "confirmed": False,
                "stop_read_error": f"{type(exc).__name__}: {exc}",
                "latch_reason": f"{label}_stop_unverified:{coin}",
            }
        if protective_stop_visible(orders):
            # The venue still owns the downside.  Flattening here would replace
            # a stop the position was built around, so leave it and say so.
            return {
                "orders_cancelled": None,
                "position_flat": None,
                "confirmed": True,
                "notified_stop_visible": True,
                "latch_reason": "",
            }
        cancelled = bool(self.execution.cancel_and_confirm_open_orders(coin))
        flat = bool(self.execution.flatten_position(coin))
        return {
            "orders_cancelled": cancelled,
            "position_flat": flat,
            "confirmed": cancelled and flat,
            "latch_reason": f"{label}_unprotected:{coin}",
        }

    def _notify_protection(self, decision: WatchdogDecision, outcome: dict[str, Any]) -> None:
        if self.notifier is None:
            return
        detail = json.dumps(outcome, ensure_ascii=False, default=str)
        try:
            if outcome.get("latch_reason"):
                self.notifier.error(
                    "watchdog_flat",
                    f"交易进程已消失（{decision.reason}），watchdog 已撤单平仓并锁死新开仓：{detail}",
                )
            else:
                self.notifier.event(
                    "watchdog_alert",
                    f"交易进程已消失（{decision.reason}），趋势腿仍由交易所止损保护，未做改动：{detail}",
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("watchdog notification failed: %s", exc)
