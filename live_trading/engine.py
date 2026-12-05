"""FCFS live strategy engine.

This is the execution brain that ties data guard + signals + SODEX execution.
It is intentionally conservative: grid signals take priority, and any grid
signal forces trend positions to close.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd

from weekend_grid_bot.grid import (
    GridQuantizationError,
    Intent,
    build_range_weekly_grid,
    lockdown_filter,
    plan as reconcile_grid,
    seed_orders,
)
from weekend_grid_bot.sodex_client import (
    POSITION_SIDE,
    TIF_GTC,
    TYPE_LIMIT,
    AmbiguousWriteError,
    SIDE_BUY,
    SIDE_SELL,
    SodexApiError,
    is_definitive_rejection,
)

from .data_guard import LiveDataGuard
from .deployment import deployment_identity
from .execution import SodexExecutionLayer
from .instance_lock import lock_owned_by_us
from .execution_semantics import (
    SymbolRules,
    expected_normalized_order,
    quantity_covering,
)
from .logger import StructuredLogger, WechatNotifier
from .prospective_shadow import EVENT_KIND, build_prospective_shadow_observation
from .risk_budget import (
    DEFAULT_GRID_MAX_STRESS_LOSS_PCT,
    DEFAULT_LIQUIDATION_SAFETY_FRACTION,
    DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE,
    grid_position_budget,
    liquidation_guard,
    trend_position_budget,
)
from .scheduler import (
    events_between,
    next_3d_session,
    next_btc_weekly,
    next_decisions,
)
from .signals import (
    DEFAULT_TREND_LOOKBACKS,
    TrendLookbacks,
    btc_signal,
    eth_signal,
    evaluate_signals,
    sol_signal,
    trend_signals,
)
from .state import DEFAULT_PATH, DRY_RUN_PATH, load_state, save_state
from .watchdog import watchdog_latch_reason


log = logging.getLogger("live_trading.engine")


class AccountControlLost(RuntimeError):
    """Raised when this process no longer owns the account's control lock."""

# After a trend stop-loss we refuse to re-open the same coin/side for 24h,
# so a stop can't thrash into an immediate re-entry.
TREND_STOP_COOLDOWN_SECONDS = 86400.0
# Grid decisions are built from closed 1h data. Once another hourly bar has
# closed, the cached decision describes an old market state and must not be
# allowed to seize a newly-freed capital pool.
GRID_SIGNAL_MAX_ENTRY_DELAY_SECONDS = 3600.0
# Identity prefix of the grid's venue-side catastrophic stop. Deliberately
# distinct from the trend's `wkg-sl-` so neither leg's cleanup can cancel the
# other's protection.
GRID_STOP_PREFIX = "wkg-gs-"
# Bounds on "the venue never told us what happened to a stop we sent" (recheck
# finding R5). An identity is observed this many times before a replacement may be
# sent, and this many unresolved identities may exist at once; beyond either bound
# the engine latches and asks a human instead of sending more signed writes.
STOP_UNRESOLVED_OBSERVATION_BUDGET = 3
STOP_UNRESOLVED_MAX_IDS = 3
# How many replacement identities may be minted while every outcome so far is
# unknown, with no stop of ours ever confirmed standing. Identity queues drain (an
# id the venue has no record of is not left pending forever), so counting the queue
# alone does not bound the writes: this counts them. Reset by any confirmation.
STOP_UNRESOLVED_MAX_REPLACEMENTS = 2
# Order-history statuses that mean the venue is finished with an identity and it
# never executed. Anything else -- including an absent history entry -- is not
# evidence that a replacement is safe to send.
STOP_TERMINAL_NO_FILL_STATUSES = frozenset(
    {"CANCELED", "CANCELLED", "EXPIRED", "REJECTED"}
)


def _is_protection_order(order: Any) -> bool:
    """Whether an open order is a protective stop rather than a grid rung.

    The grid planner cancels every order it cannot map to a level, and both
    protective stops are placed *outside* the range on purpose, so this
    distinction has to be made before reconciliation sees them.
    """
    identity = str((order or {}).get("clOrdID") or "")
    return identity.startswith(GRID_STOP_PREFIX) or identity.startswith("wkg-sl-")


def _supports_venue_protection(dry_run: bool, execution: Any) -> bool:
    """Whether this process can place a real venue-side stop.

    True only for a live process on the venue execution layer.  The replay
    backends keep their previous behaviour, so every recorded backtest stays
    comparable: the grid stop is a live-only safety net, not a strategy change.
    Tests override the engine attribute directly rather than monkeypatching the
    backend type.
    """
    return bool(not dry_run and isinstance(execution, SodexExecutionLayer))


def _execution_total_width(
    coin: str,
    signal: dict[str, Any],
    fallback_width: float,
) -> float:
    """Resolve the grid width used by execution and risk sizing."""
    if coin in {"BTC", "ETH"}:
        research_half_width = signal.get("research_half_width_pct")
        if research_half_width is None:
            research_half_width = signal.get("width") or fallback_width
        return 2.0 * float(research_half_width)
    return float(signal.get("width") or fallback_width)


@dataclass
class GridLeg:
    coin: str
    anchor: float
    width: float
    levels: int
    notional: float
    started_at: datetime
    scheduled_end_at: datetime
    grid: Any
    size_base: float
    prev_active: dict[str, dict[str, Any]] = field(default_factory=dict)
    seeded: bool = False
    seed_pending_levels: list[int] = field(default_factory=list)
    rng72: float = 0.0
    min_hours: float | None = None
    range_mult: float | None = None
    er_max: float | None = None
    disaster_stop: float = 0.06
    lock_levels: int = 0
    frozen_orders: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Identity of the venue-side reduce-only stop currently covering this grid's
    # net inventory, or None when nothing has been armed yet.
    stop_identity: str | None = None
    # The trigger that stop was armed at, kept so a fill detected after a
    # restart can be recorded against the price that actually fired instead of
    # whatever the ticker says later. This is the *normalized* price -- what the
    # venue was actually asked for (audit finding F03).
    stop_price: float | None = None
    # The normalized quantity that stop covers, and the identities we sent but
    # could not confirm. Both persist so a restart reconciles what exists
    # instead of minting a new identity for an order that may already be live
    # (audit finding F07).
    stop_quantity: float | None = None
    unresolved_stop_ids: list[str] = field(default_factory=list)
    # How many times we have observed each unresolved identity without learning its
    # terminal outcome. A replacement is only sent once this budget is spent, so one
    # lost acknowledgement cannot become an unbounded pile of stops (recheck finding
    # R5). Persisted, so a crash loop cannot reset the budget by restarting.
    stop_unresolved_attempts: dict[str, int] = field(default_factory=dict)
    # Replacements sent while no stop of ours has ever been confirmed standing.
    # Cleared by a confirmation; persisted so a crash loop cannot reset it.
    stop_unresolved_replacements: int = 0
    # Set when an exit was requested but could not be confirmed. Monotone: while
    # it is true the leg may only cancel and reduce, never place (audit finding
    # F05). Persisted, so a restart continues the exit instead of resuming.
    exit_pending: bool = False
    exit_reason: str = ""


@dataclass
class TrendLeg:
    coin: str
    side: int
    qty: float
    entry: float
    stop: float
    equity_at_entry: float
    started_at: datetime


class LiveEngine:
    def __init__(
        self,
        config: Any,
        dry_run: bool = True,
        *,
        guard: Any | None = None,
        execution: Any | None = None,
        state_path: str | None = None,
        persist_state: bool = True,
        restore_state: bool | None = None,
        enable_notifications: bool | None = None,
        enable_prospective_shadow_observation: bool | None = None,
        instance_lock: Any | None = None,
    ):
        self.config = config
        self.dry_run = dry_run
        # Confirmation backoff hook. Live operation keeps the real wall-clock
        # sleep; the replay harness substitutes a no-op because its execution
        # backend is a deterministic in-process simulator with no propagation
        # latency to model. See _pause().
        self._pause_hook = time.sleep
        self.guard = guard or LiveDataGuard(config.raw)
        self.execution = execution or SodexExecutionLayer(config)
        if enable_prospective_shadow_observation is None:
            enable_prospective_shadow_observation = bool(
                not dry_run
                and persist_state
                and isinstance(self.execution, SodexExecutionLayer)
            )
        self.enable_prospective_shadow_observation = bool(
            enable_prospective_shadow_observation
        )
        self.state_path = state_path or (DRY_RUN_PATH if dry_run else DEFAULT_PATH)
        self.persist_state = persist_state
        # Which code and which configuration this process is actually running.
        # Resolved only when this instance persists state (live/dry-run), so the
        # replay harness and its determinism are untouched by a Git probe.
        self.deployment: dict[str, Any] = (
            deployment_identity(getattr(config, "path", None)) if persist_state else {}
        )
        self.logger = StructuredLogger()
        if enable_notifications is None:
            enable_notifications = not dry_run
        self.notifier = WechatNotifier(
            config.raw.get("runtime", {}).get("wechat_webhook", "")
            if enable_notifications
            else ""
        )
        # Whether this process can place a real venue-side stop. True only for a
        # live process talking to the venue execution layer: the replay backends
        # keep their previous behaviour, so every recorded backtest stays
        # comparable (the grid stop is a live-only safety net, not a strategy
        # change). Tests set this attribute directly instead of monkeypatching
        # the backend type.
        self.supports_venue_protection = _supports_venue_protection(
            dry_run, self.execution
        )
        self.grid_leg: GridLeg | None = None
        self.trend_leg: TrendLeg | None = None
        self.grid_signal_cache: dict[str, dict[str, Any]] = {
            "BTC": {},
            "ETH": {},
            "SOL": {},
        }
        self.trend_signal_cache: dict[str, dict[str, Any]] = {}
        self.last_monitor: dict[str, Any] = {}
        self.monitor_error_active = False
        self.monitor_error_last_log_at = 0.0
        # A brand-new deployment catches the most recent weekly/3-day/daily
        # decisions instead of silently starting after them.
        self.last_eval_utc = self._now() - timedelta(days=7)
        self.pending_decisions: dict[str, dict[str, Any]] = {}
        self.last_trend_stop_utc: dict[str, dict[str, Any]] = {}
        self.last_grid_stop: dict[str, dict[str, Any]] = {}
        self.pending_trend_entry: dict[str, Any] | None = None
        self.account_safety_latched = False
        self.account_safety_reason = ""
        # The account's control token, when this process holds one. Every
        # mutating entry point re-checks it (`_require_account_control`), which is
        # what stops a live engine from writing after a watchdog took the account.
        self.instance_lock = instance_lock
        self.execution.connect(set_leverage=not dry_run)
        if restore_state is None:
            restore_state = not dry_run
        if restore_state:
            load_state(self, self.state_path)
            self._reconcile_state_with_exchange()

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def _semantic_hourly_bars(self) -> int:
        """How deep the ETH semantic rebuild needs the hourly frame (F08).

        Derived from how far behind the frozen cache is, per tick: the cache
        loader is memoised on the file's identity, so this is a cheap check, and
        a long-running process has to notice when the cache falls further behind.
        """
        try:
            from .signals import required_semantic_hourly_bars

            return int(required_semantic_hourly_bars(before=self._now()))
        except Exception:  # noqa: BLE001 - a helper here must not break the tick
            return 0

    def _snapshot(self) -> dict[str, Any]:
        return self.guard.snapshot(semantic_hourly_bars=self._semantic_hourly_bars())

    def _account_control_held(self) -> bool:
        """Whether this process still owns the account's control lock.

        An engine built without a lock (the replay harness, most tests) is not
        an account writer, so it is trivially "held". A live engine holds the
        lock `run_live.py` acquired and must stop writing the moment the file no
        longer names its own PID -- that is what makes the watchdog's ownership
        real rather than observed (audit finding F06).
        """
        lock = getattr(self, "instance_lock", None)
        if lock is None or self.dry_run:
            return True
        return lock_owned_by_us(getattr(lock, "path", None))

    def _require_account_control(self) -> None:
        if self._account_control_held():
            return
        self.account_safety_latched = True
        self.account_safety_reason = "account_control_lost"
        self.logger.event(
            "account_control_lost",
            path=str(getattr(getattr(self, "instance_lock", None), "path", None)),
        )
        self.notifier.error(
            "account_control_lost",
            "账户控制权已不在本进程（可能被 watchdog 接管），已停止所有写操作并锁死新开仓",
        )
        raise AccountControlLost("account control is held by another process")

    def _save_state(self) -> None:
        if self.persist_state:
            save_state(self, self.state_path)

    def _grid_signal_max_entry_delay_seconds(self) -> float:
        raw = getattr(self.config, "raw", {}) or {}
        runtime = raw.get("runtime", {}) if isinstance(raw, dict) else {}
        try:
            return max(
                0.0,
                float(
                    runtime.get(
                        "grid_signal_max_entry_delay_seconds",
                        GRID_SIGNAL_MAX_ENTRY_DELAY_SECONDS,
                    )
                ),
            )
        except (TypeError, ValueError):
            return GRID_SIGNAL_MAX_ENTRY_DELAY_SECONDS

    def _risk_budget_config(self) -> dict[str, Any]:
        raw = getattr(self.config, "raw", {}) or {}
        if not isinstance(raw, dict):
            return {}
        cfg = raw.get("risk_budget", {})
        return cfg if isinstance(cfg, dict) else {}

    def _liquidation_safety_fraction(self) -> float:
        """`risk_budget.liquidation_safety_fraction`, defaulting to half the position's margin."""
        try:
            return float(
                self._risk_budget_config().get(
                    "liquidation_safety_fraction", DEFAULT_LIQUIDATION_SAFETY_FRACTION
                )
            )
        except (TypeError, ValueError):
            return DEFAULT_LIQUIDATION_SAFETY_FRACTION

    def _venue_leverage(self) -> float:
        """The leverage the venue holds the position at; it is what sets the liquidation distance."""
        try:
            leverage = float(getattr(self.config, "leverage", 0) or 0)
        except (TypeError, ValueError):
            leverage = 0.0
        return leverage if leverage > 0 else 1.0

    def _liquidation_guard_for(self, *, stop_move_pct: float, inventory_fraction: float = 1.0):
        return liquidation_guard(
            venue_leverage=self._venue_leverage(),
            stop_move_pct=stop_move_pct,
            inventory_fraction=inventory_fraction,
            safety_fraction=self._liquidation_safety_fraction(),
        )

    @staticmethod
    def _grid_signal_scheduled_time(signal: dict[str, Any]) -> datetime | None:
        raw = signal.get("scheduled_utc")
        if not raw:
            return None
        try:
            scheduled = datetime.fromisoformat(str(raw))
        except (TypeError, ValueError):
            return None
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=timezone.utc)
        return scheduled.astimezone(timezone.utc)

    def _grid_signal_is_fresh(self, signal: dict[str, Any]) -> bool:
        raw_scheduled = signal.get("scheduled_utc")
        scheduled = self._grid_signal_scheduled_time(signal)
        if scheduled is None:
            # Missing schedule means an ad-hoc/status signal from a fresh snapshot.
            # A present-but-unparseable schedule is untrusted persisted/cached input
            # and must fail closed instead of masquerading as ad-hoc.
            return not bool(raw_scheduled)
        age_seconds = (self._now() - scheduled).total_seconds()
        if age_seconds <= 0:
            return True
        return age_seconds <= self._grid_signal_max_entry_delay_seconds()

    def _invalidate_stale_grid_signal(self, coin: str, signal: dict[str, Any]) -> None:
        scheduled = self._grid_signal_scheduled_time(signal)
        age_seconds = (
            max(0.0, (self._now() - scheduled).total_seconds())
            if scheduled is not None
            else None
        )
        self.grid_signal_cache[coin] = {
            **signal,
            "deploy": False,
            "reason": "stale_grid_signal",
            "expired_at_utc": self._now().isoformat(),
        }
        self.logger.event(
            "grid_skip",
            coin=coin,
            reason="stale_grid_signal",
            scheduled_utc=signal.get("scheduled_utc"),
            age_seconds=round(age_seconds, 1) if age_seconds is not None else None,
            max_entry_delay_seconds=self._grid_signal_max_entry_delay_seconds(),
        )

    def _expire_stale_grid_signals(self) -> None:
        for coin, signal in list(self.grid_signal_cache.items()):
            if signal.get("deploy") and not self._grid_signal_is_fresh(signal):
                self._invalidate_stale_grid_signal(coin, signal)

    def _grid_session_end(
        self,
        coin: str,
        signal: dict[str, Any],
        started_at: datetime | None = None,
    ) -> datetime:
        scheduled = self._grid_signal_scheduled_time(signal)
        if scheduled is not None:
            return scheduled + timedelta(days=7 if coin == "BTC" else 3)
        base = started_at or self._now()
        return next_btc_weekly(base) if coin == "BTC" else next_3d_session(base)

    def available_margin(self) -> float:
        val = self.execution.available_margin(next(iter(self.execution.clients)))
        return max(float(val or 0.0), 0.0)

    def notional_for_pool(self) -> float:
        configured = self.config.capital_total_usd
        if configured:
            return float(configured) * float(self.config.leverage)
        return self.available_margin() * float(self.config.leverage)

    def _grid_enabled(self, coin: str) -> bool:
        """Whether this coin's grid may deploy at all: `symbols.<COIN>.grid.enabled`, default true.

        The same switch the replay expresses as `--disable-grid`, which the E41 arms used. The decision
        is still EVALUATED and recorded when a grid is disabled -- the signal keeps its features and its
        `scheduled_utc` -- so the dashboard and the log still show what the disabled grid would have
        done; it simply cannot deploy, and therefore also cannot preempt an active trend via
        `grid_signal_priority`.

        Absent key means enabled, so every configuration written before this switch existed keeps its
        behaviour, including the frozen arms' configs. An engine without a config (the test harnesses
        build one with `object.__new__`) is also treated as enabled.
        """
        symbols = getattr(getattr(self, "config", None), "symbols", None) or {}
        info = symbols.get(coin) or {}
        grid = info.get("grid") or {}
        return bool(grid.get("enabled", True))

    def _apply_grid_admission(self, coin: str, signal: dict[str, Any]) -> dict[str, Any]:
        """Mark a freshly evaluated grid signal undeployable when its grid is switched off."""
        if self._grid_enabled(coin):
            return signal
        self.logger.event(
            "grid_skip",
            coin=coin,
            reason="grid_disabled_by_config",
            scheduled_utc=signal.get("scheduled_utc"),
        )
        return {**signal, "deploy": False, "reason": "grid_disabled_by_config"}

    def _deployable_grid_signals(self) -> dict[str, dict[str, Any]]:
        """Cached grid signals that may take the pool this tick, in FCFS order (BTC > ETH > SOL)."""
        return {
            coin: sig
            for coin, sig in self.grid_signal_cache.items()
            if sig.get("deploy") and self._grid_enabled(coin)
        }

    def _trend_lookbacks(self) -> TrendLookbacks:
        """The trend leg's lookbacks from the config, with the frozen values as defaults."""
        raw = getattr(getattr(self, "config", None), "raw", None) or {}
        entry_exit = (raw.get("trend_leg") or {}).get("entry_exit") or {}
        try:
            return TrendLookbacks(
                entry=int(entry_exit.get("entry_donchian", DEFAULT_TREND_LOOKBACKS.entry)),
                exit=int(entry_exit.get("exit_donchian", DEFAULT_TREND_LOOKBACKS.exit)),
                ma_filter=int(entry_exit.get("ma_filter", DEFAULT_TREND_LOOKBACKS.ma_filter)),
                long_only=bool(entry_exit.get("long_only", DEFAULT_TREND_LOOKBACKS.long_only)),
            )
        except (TypeError, ValueError) as exc:
            # Fail closed on an unreadable lookback rather than silently trading the defaults.
            raise ValueError(f"trend_leg.entry_exit is not usable: {entry_exit!r}") from exc

    def _grid_gate_section(self, coin: str) -> dict[str, Any] | None:
        """`symbols.<COIN>.grid.slowvol_gate`, or None when the coin has no such section.

        The signal path receives a snapshot rather than the config object, so the engine hands the gate its
        settings through the snapshot. An absent section means the gate is OFF, which is how every stored
        arm was measured.
        """
        symbols = getattr(getattr(self, "config", None), "symbols", None) or {}
        grid = (symbols.get(coin) or {}).get("grid") or {}
        section = grid.get("slowvol_gate")
        return section if isinstance(section, dict) else None

    def _attach_gate_history(self, snap: dict[str, Any], coin: str = "ETH") -> dict[str, Any] | None:
        """Put the gate's own settings and daily history into a snapshot, only when it is enabled.

        The history is a separate fetch because the gate needs 1500 daily bars while an ordinary ETH grid
        snapshot carries hourly bars only; skipping the fetch when the gate is off keeps the common path
        unchanged and keeps tests that build snapshots without a market DB working.
        """
        section = self._grid_gate_section(coin)
        if not (section or {}).get("enabled") or coin not in snap:
            return section
        if "klines_1d" in snap[coin]:
            return section
        try:
            guard = self.guard
            fetch = getattr(guard, "daily_klines_for_gate", None)
            if fetch is None:
                return section
            symbols = getattr(getattr(self, "config", None), "symbols", None) or {}
            symbol = snap[coin].get("binance_symbol") or (symbols.get(coin) or {}).get("binance_symbol")
            if not symbol:
                return section
            snap[coin]["klines_1d"] = fetch(symbol)
        except Exception as exc:  # noqa: BLE001 - the gate fails closed downstream, not here
            self.logger.event(
                "grid_gate_history_unavailable",
                coin=coin,
                error=f"{type(exc).__name__}: {exc}",
            )
        return section

    def status(self) -> dict[str, Any]:
        snap = self._snapshot()
        snap["grid_slowvol_gate"] = self._attach_gate_history(snap)
        signals = evaluate_signals(snap, self._trend_lookbacks())
        positions = self.execution.get_positions()
        open_orders = self.execution.get_open_orders()
        return {
            "ts_utc": self._now().isoformat(),
            "data_status": snap.get("data_status"),
            "signals": signals,
            "positions": positions,
            "open_order_count": {k: len(v) for k, v in open_orders.items()},
            "grid_leg": self.grid_leg.coin if self.grid_leg else None,
            "trend_leg": self.trend_leg.coin if self.trend_leg else None,
            "available_margin": round(self.available_margin(), 2),
            "dry_run": self.dry_run,
            "heartbeat_utc": self._now().isoformat(),
            "watchdog_latch": watchdog_latch_reason(),
            "deployment": getattr(self, "deployment", {}) or {},
        }

    def _cancel_all(
        self, coin: str, expected_clord_ids: set[str] | None = None
    ) -> bool:
        self._require_account_control()
        if self.dry_run:
            return True
        confirm = getattr(self.execution, "cancel_and_confirm_open_orders", None)
        if confirm is not None:
            return bool(confirm(coin, expected_clord_ids=expected_clord_ids))
        self.execution.cancel_all_open_orders(coin)
        return not bool(self.execution.get_open_orders_for(coin))

    def _flatten(self, coin: str) -> bool:
        self._require_account_control()
        if self.dry_run:
            return True
        return bool(self.execution.flatten_position(coin))

    def _entry_is_safe(self) -> bool:
        """Fail closed when exchange state is unknown or belongs to no active leg."""
        if self.account_safety_latched:
            self.logger.event(
                "entry_blocked",
                reason="account_safety_latched",
                detail=self.account_safety_reason,
            )
            return False
        # The out-of-process watchdog records its decisions in its own latch
        # file.  Reading it here, on every entry attempt, is what stops a
        # process that was declared abandoned (and may have been flattened under
        # it) from quietly resuming entries after it revives: its in-memory flag
        # would otherwise say the account is fine.
        watchdog_latch = watchdog_latch_reason()
        if watchdog_latch:
            self.logger.event(
                "entry_blocked", reason="watchdog_latched", detail=watchdog_latch
            )
            return False
        try:
            positions = self.execution.get_positions()
            orders = self.execution.get_open_orders()
        except Exception as exc:  # noqa: BLE001
            self.account_safety_latched = True
            self.account_safety_reason = f"exchange_state_unavailable: {type(exc).__name__}: {exc}"
            self.logger.event("entry_blocked", reason="exchange_state_unavailable")
            return False
        tracked = {
            leg.coin
            for leg in (self.grid_leg, self.trend_leg)
            if leg is not None
        }
        unmanaged_positions = [
            coin
            for coin, pos in positions.items()
            if coin not in tracked
            and pos
            and abs(float(pos.get("quantity") or 0.0)) > 1e-12
        ]
        unknown_orders = [
            coin
            for coin, coin_orders in orders.items()
            if coin not in tracked and coin_orders
        ]
        if unmanaged_positions or unknown_orders:
            self.account_safety_latched = True
            self.account_safety_reason = (
                f"unmanaged_positions={unmanaged_positions}, unknown_orders={unknown_orders}"
            )
            self.logger.event(
                "entry_blocked",
                reason="unmanaged_exchange_state",
                positions=unmanaged_positions,
                orders=unknown_orders,
            )
            self.notifier.error(
                "account_safety_latched",
                f"检测到未管理仓位/订单，已禁止新开仓：{self.account_safety_reason}",
            )
            return False
        return True

    def _start_grid(self, coin: str, signal: dict[str, Any]) -> None:
        self._require_account_control()
        if self.grid_leg is not None:
            return
        if not self._grid_enabled(coin):
            # Fail closed here too: this method preempts an active trend (grid_signal_priority), so a
            # disabled grid must not be able to reach that branch through any caller.
            self.grid_signal_cache[coin] = {
                **signal,
                "deploy": False,
                "reason": "grid_disabled_by_config",
            }
            self.logger.event(
                "grid_skip",
                coin=coin,
                reason="grid_disabled_by_config",
                scheduled_utc=signal.get("scheduled_utc"),
            )
            return
        if not self._grid_signal_is_fresh(signal):
            self._invalidate_stale_grid_signal(coin, signal)
            return
        stop_state = self.last_grid_stop.get(coin) or {}
        if stop_state:
            cooldown_raw = stop_state.get("cooldown_until")
            cooldown_until = datetime.fromisoformat(cooldown_raw) if cooldown_raw else None
            if cooldown_until and cooldown_until.tzinfo is None:
                cooldown_until = cooldown_until.replace(tzinfo=timezone.utc)
            if cooldown_until and self._now() < cooldown_until:
                self.grid_signal_cache[coin] = {
                    **signal,
                    "deploy": False,
                    "reason": "stop_cooldown",
                    "cooldown_until": cooldown_until.isoformat(),
                }
                self.logger.event(
                    "grid_skip",
                    coin=coin,
                    reason="stop_cooldown",
                    cooldown_until=cooldown_until.isoformat(),
                )
                return
            stop_price = float(stop_state.get("price") or 0.0)
            recover = float(
                self.config.symbols[coin]["grid"].get("stop_distance_recover", 0.0)
            )
            current = float(self.execution.clients[coin].get_ticker().get("mid") or 0.0)
            if stop_price > 0 and recover > 0 and abs(current / stop_price - 1.0) < recover:
                self.grid_signal_cache[coin] = {
                    **signal,
                    "deploy": False,
                    "reason": "stop_distance_not_recovered",
                }
                self.logger.event(
                    "grid_skip",
                    coin=coin,
                    reason="stop_distance_not_recovered",
                    stop_price=stop_price,
                    current_price=current,
                )
                return
        info = self.config.symbols[coin]
        anchor = float(self.execution.clients[coin].get_ticker().get("mid") or 0.0)
        if anchor <= 0:
            log.warning("skip %s grid: no anchor price", coin)
            return
        width = _execution_total_width(
            coin,
            signal,
            self._grid_width(coin, signal),
        )
        levels = int(info["grid"]["levels"])
        tick = float(self.execution.states[coin].symbol_info.get("tickSize") or 1.0)
        try:
            grid = build_range_weekly_grid(anchor, width, levels, tick)
        except GridQuantizationError:
            reason = "grid_unconstructable_after_tick_quantization"
            self.grid_signal_cache[coin] = {
                **signal,
                "deploy": False,
                "reason": reason,
            }
            self.logger.event(
                "grid_skip",
                coin=coin,
                reason=reason,
                anchor=anchor,
                width=width,
                levels=levels,
                tick_size=tick,
                scheduled_utc=signal.get("scheduled_utc"),
            )
            return
        if (
            coin == "ETH"
            and getattr(self, "enable_prospective_shadow_observation", False)
            and self.trend_leg is not None
        ):
            self._record_prospective_shadow_observation(signal)
        if self.trend_leg is not None:
            self._stop_trend("grid_signal_priority")
            if self.trend_leg is not None:
                return
        if not self._entry_is_safe():
            return
        positions = self.execution.get_positions()
        existing = positions.get(coin)
        if existing and abs(existing.get("quantity", 0.0)) > 1e-12:
            msg = f"{coin} 已有仓位，跳过网格部署"
            log.warning(msg)
            self.logger.event("grid_skip", coin=coin, reason="existing_position")
            self.notifier.error("grid_existing_position", msg)
            return
        equity = self.available_margin()
        if equity <= 0:
            log.warning("skip %s grid: no available margin", coin)
            self.logger.event("grid_skip", coin=coin, reason="no_margin")
            self.notifier.error("no_margin_grid", f"{coin} 网格部署失败：可用保证金不足")
            return
        lock_levels = int(info["grid"].get("lock_levels", 0))
        disaster_stop = float(info["grid"].get("disaster_stop", 0.06))
        requested_notional = self.notional_for_pool()
        risk_cfg = self._risk_budget_config()
        budget = grid_position_budget(
            equity=equity,
            requested_notional=requested_notional,
            width=width,
            levels=levels,
            lock_levels=lock_levels,
            disaster_stop=disaster_stop,
            max_stress_loss_pct=float(
                risk_cfg.get(
                    "grid_max_stress_loss_pct",
                    DEFAULT_GRID_MAX_STRESS_LOSS_PCT,
                )
            ),
        )
        notional = budget.notional
        # AUDIT §30.1: the engine has no liquidation model, so this is the only place that keeps a grid
        # from being opened whose own disaster stop is farther away than isolated-margin liquidation.
        # `adverse_move_pct` is the budget's own stress move (the band edge plus the disaster stop) and
        # `inventory_fraction` is how much of the notional is expected to be built by then.
        guard = self._liquidation_guard_for(
            stop_move_pct=budget.adverse_move_pct,
            inventory_fraction=budget.inventory_fraction,
        )
        self.logger.event(
            "grid_risk_budget",
            coin=coin,
            requested_notional=round(budget.requested_notional, 6),
            allowed_notional=round(budget.notional, 6),
            effective_leverage=round(budget.effective_leverage, 6),
            estimated_stress_loss_usd=round(budget.estimated_stress_loss_usd, 6),
            estimated_stress_loss_pct=round(budget.estimated_stress_loss_pct, 6),
            inventory_fraction=round(budget.inventory_fraction, 6),
            adverse_move_pct=round(budget.adverse_move_pct, 6),
            capped=budget.capped,
            cap_reason=budget.cap_reason,
            venue_leverage=guard.venue_leverage,
            liquidation_move_pct=round(guard.liquidation_move_pct, 6),
            loss_at_stop_over_margin=round(guard.loss_at_stop_over_margin, 6),
            safety_fraction=guard.safety_fraction,
            liquidation_guard_allowed=guard.allowed,
        )
        if not guard.allowed:
            # Fail closed: no grid at this venue leverage, and say which number decided it.
            log.warning("skip %s grid: %s", coin, guard.reason)
            self.logger.event(
                "grid_skip",
                coin=coin,
                reason="liquidation_risk",
                venue_leverage=guard.venue_leverage,
                liquidation_move_pct=round(guard.liquidation_move_pct, 6),
                stop_move_pct=round(guard.stop_move_pct, 6),
                loss_at_stop_over_margin=round(guard.loss_at_stop_over_margin, 6),
                safety_fraction=guard.safety_fraction,
                scheduled_utc=signal.get("scheduled_utc"),
            )
            self.notifier.error(
                "grid_liquidation_risk",
                f"{coin} 网格跳过：止损距离 {guard.stop_move_pct:.2%} 在 {guard.venue_leverage:g}x 下会先被强平"
                f"（占保证金 {guard.loss_at_stop_over_margin:.2f}，上限 {guard.safety_fraction:.2f}）",
            )
            self.grid_signal_cache[coin] = {
                **signal,
                "deploy": False,
                "reason": "liquidation_risk",
            }
            return
        size_base = notional / max(1, levels) / anchor
        self.grid_leg = GridLeg(
            coin=coin,
            anchor=anchor,
            width=width,
            levels=levels,
            notional=notional,
            started_at=self._now(),
            scheduled_end_at=self._grid_session_end(coin, signal),
            grid=grid,
            size_base=size_base,
            prev_active={},
            seeded=False,
            rng72=float(signal.get("rng72") or 0.0),
            min_hours=(
                float(info["grid"]["early_stop"]["min_hours"])
                if "early_stop" in info["grid"]
                else None
            ),
            range_mult=(
                float(info["grid"]["early_stop"]["range_mult"])
                if "early_stop" in info["grid"]
                else None
            ),
            er_max=(
                float(info["grid"]["early_stop"]["er_max"])
                if "early_stop" in info["grid"]
                else None
            ),
            disaster_stop=disaster_stop,
            lock_levels=lock_levels,
        )
        self._reconcile_grid(initial=True)
        log.info("start grid %s anchor=%s width=%s notional=%s", coin, anchor, width, notional)
        self.logger.event("grid_start", coin=coin, anchor=anchor, width=width, notional=notional)
        self.notifier.event("🧩 网格开仓", f"{coin} 锚点 {anchor} 宽度 {width:.2%} 名义 {notional:.1f}")

    def _grid_width(self, coin: str, signal: dict[str, Any]) -> float:
        return float(signal.get("rng72", 0.03))

    def _record_prospective_shadow_observation(
        self,
        candidate_signal: dict[str, Any],
    ) -> None:
        """Record a live-only shadow observation without affecting control flow."""
        try:
            trend_leg = self.trend_leg
            if trend_leg is None:
                return
            client = self.execution.clients[trend_leg.coin]
            ticker = client.get_ticker()
            trend_price = ticker.get("last")
            if trend_price is None:
                trend_price = ticker.get("mid")
            observation = build_prospective_shadow_observation(
                active_trend=trend_leg,
                trend_signal=self.trend_signal_cache.get(trend_leg.coin, {}),
                candidate_signal=candidate_signal,
                trend_price=trend_price,
                observed_utc=self._now(),
            )
            self.logger.event(EVENT_KIND, **observation)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "prospective shadow observation failed open: %s: %s",
                type(exc).__name__,
                exc,
            )

    def _reconcile_grid(self, initial: bool = False) -> None:
        self._require_account_control()
        if self.grid_leg is None:
            return
        leg = self.grid_leg
        # An unconfirmed exit is monotone (audit finding F05): until it is
        # confirmed, the only permitted actions are cancels and reductions. This
        # runs before anything reads the book, so no placement can happen even if
        # the risk check that requested the exit no longer triggers.
        if leg.exit_pending:
            self._retry_pending_grid_exit()
            return
        state = self.execution.states[leg.coin]
        # Protective stops are not grid rungs. The grid planner treats every
        # order it cannot map to a level as an orphan and cancels it, so handing
        # it a `wkg-gs-*` stop (which sits *outside* the range by construction)
        # would cancel the venue protection on the next tick and re-arm it on the
        # one after — a protection that is absent every other tick. The same
        # applies to the trend's `wkg-sl-*` if the two legs ever coexist.
        open_orders = [
            order for order in self.execution.get_open_orders_for(leg.coin)
            if not _is_protection_order(order)
        ]
        traded = state.client.recent_trade_clord_ids(100)
        # `None` is a failed read, not an empty answer: we cannot tell which rungs
        # filled, so we cannot know which rungs should exist. Freeze the placements
        # and keep every identity -- a failed query must not manufacture a
        # non-reduce-only replacement order (recheck finding R1). Cancels stay
        # allowed: removing exposure is safe with an unknown book.
        history_unreadable = traded is None
        if not leg.seeded and not leg.seed_pending_levels:
            leg.seed_pending_levels = [
                order.level_index
                for order in seed_orders(
                    leg.grid, leg.anchor, mode="neutral", skip_band=0.25
                )
            ]
        # Initial seeding is handled explicitly below.  The shared planner only
        # reconciles identities that were actually observed/sent; this prevents
        # an order that filled before the next tick from being confused with a
        # level that was never issued because of the 8-write budget.
        result = reconcile_grid(
            open_orders=open_orders,
            prev_active=leg.prev_active,
            grid=leg.grid,
            mid=float(state.client.get_ticker().get("mid") or leg.anchor),
            anchor=leg.anchor,
            size_base=leg.size_base,
            mode="neutral",
            skip_band=0.25,
            seeded=True,
            max_writes=8,
            max_open_orders=80,
            traded=traded,
            lost_keys=set(),
        )
        pos = self.execution.get_positions().get(leg.coin) or {}
        pos_signed = float(pos.get("quantity") or 0.0)
        place_intents = [intent for intent in result["intents"] if intent.kind == "place"]
        other_intents = [intent for intent in result["intents"] if intent.kind != "place"]
        locked = (False, False)
        if leg.lock_levels > 0:
            kept, extra_cancels, frozen, next_active, locked = lockdown_filter(
                place_intents,
                open_orders,
                result["next_active"],
                pos_signed,
                leg.lock_levels,
                leg.size_base,
            )
            result["next_active"] = next_active
            leg.frozen_orders.update(frozen)
            other_intents.extend(Intent(kind="cancel", order_id=oid) for oid in extra_cancels)
            place_intents = kept
            if not any(locked) and leg.frozen_orders:
                occupied = {
                    int(info["level_index"])
                    for info in result["next_active"].values()
                    if info.get("level_index") is not None
                }
                for key in list(leg.frozen_orders):
                    info = leg.frozen_orders.pop(key)
                    level_index = int(info["level_index"])
                    if level_index in occupied:
                        continue
                    place_intents.append(Intent(kind="place", order=dict(info)))
                    occupied.add(level_index)
                    if len(other_intents) + len(place_intents) >= 8:
                        break

        mutations_frozen = history_unreadable or any(
            bool(order.get("_ambiguous_pending")) for order in open_orders
        )
        if history_unreadable:
            # The planner already preserved the identities it could not resolve;
            # this is the second half of the same rule, on the write side. Logged
            # even when nothing was pending, so an operator can see that the grid is
            # frozen rather than merely quiet.
            self.logger.event(
                "grid_placements_frozen", coin=leg.coin,
                reason="trade_history_unreadable", withheld=len(place_intents),
            )
            place_intents = []
        desired_seed = {
            order.level_index: order
            for order in seed_orders(
                leg.grid, leg.anchor, mode="neutral", skip_band=0.25
            )
        }
        occupied_levels = {
            int(info["level_index"])
            for info in result["next_active"].values()
            if info.get("level_index") is not None
        }
        occupied_levels.update(
            int(intent.order["level_index"])
            for intent in place_intents
            if intent.order and intent.order.get("level_index") is not None
        )
        # A visible order on a still-pending level proves that the level was
        # already issued before this state snapshot (for example after restart
        # or after a later write in the previous bounded batch).
        leg.seed_pending_levels = [
            idx for idx in leg.seed_pending_levels if idx not in occupied_levels
        ]
        if not mutations_frozen and leg.seed_pending_levels:
            write_slots = max(0, 8 - len(other_intents) - len(place_intents))
            open_slots = max(0, 80 - len(open_orders) - len(place_intents))
            long_locked, short_locked = locked
            for level_index in list(leg.seed_pending_levels):
                if write_slots <= 0 or open_slots <= 0:
                    break
                seed = desired_seed.get(level_index)
                if seed is None:
                    leg.seed_pending_levels.remove(level_index)
                    continue
                if (
                    (seed.side == SIDE_BUY and long_locked)
                    or (seed.side == SIDE_SELL and short_locked)
                ):
                    continue
                place_intents.append(
                    Intent(
                        kind="place",
                        order={
                            "level_index": seed.level_index,
                            "side": seed.side,
                            "price": seed.price,
                            "size": leg.size_base,
                            "reduce_only": seed.reduce_only,
                            "_initial_seed": True,
                        },
                    )
                )
                occupied_levels.add(level_index)
                write_slots -= 1
                open_slots -= 1
        result["intents"] = (other_intents + place_intents)[:8]

        try:
            for sequence, intent in enumerate(result["intents"]):
                if intent.kind == "cancel":
                    if not self.dry_run:
                        state.client.cancel_order(state.symbol_id, {"orderID": intent.order_id})
                    continue
                if intent.kind != "place" or not intent.order:
                    continue
                order = intent.order
                if self.dry_run:
                    identity = (
                        f"drygrid-{leg.coin}-{int(order['level_index'])}-"
                        f"{int(time.time() * 1000)}-{sequence}"
                    )
                else:
                    payload = {
                        "clOrdID": f"livegrid-{leg.coin}-{int(time.time()*1000)}-{sequence}",
                        "modifier": 1,
                        "side": order["side"],
                        "type": 1,
                        "timeInForce": 1,
                        "price": str(order["price"]),
                        "quantity": str(order["size"]),
                        "reduceOnly": order.get("reduce_only", False),
                        "positionSide": 1,
                    }
                    try:
                        state.client.place_orders(state.symbol_id, [payload])
                    except AmbiguousWriteError:
                        # The execution wrapper has already journaled and exposed
                        # its final identity. Treat the write as sent/unknown, not
                        # as budget that can be retried under a new identity.
                        identity = str(payload["clOrdID"])
                        result["next_active"][identity] = {
                            "level_index": int(order["level_index"]),
                            "side": order["side"],
                            "price": order["price"],
                            "size": order["size"],
                        }
                        if order.get("_initial_seed"):
                            leg.seed_pending_levels = [
                                idx
                                for idx in leg.seed_pending_levels
                                if idx != int(order["level_index"])
                            ]
                        raise
                    identity = str(payload["clOrdID"])
                result["next_active"][identity] = {
                    "level_index": int(order["level_index"]),
                    "side": order["side"],
                    "price": order["price"],
                    "size": order["size"],
                }
                if order.get("_initial_seed"):
                    leg.seed_pending_levels = [
                        idx
                        for idx in leg.seed_pending_levels
                        if idx != int(order["level_index"])
                    ]
        finally:
            leg.prev_active = result["next_active"]
            leg.seeded = not leg.seed_pending_levels
            self._save_state()

    def _attempt_grid_exit(self, leg: GridLeg, reason: str) -> bool:
        """Cancel the book and flatten, confirming both. Shared by every exit.

        A failed attempt is *remembered on the leg* rather than only latched
        (audit finding F05, 2026-09-17): the next tick must continue the exit
        instead of reconciling the grid as if nothing had happened.

        The intent is recorded and **persisted before the first external call**.
        Setting it afterwards left a hole for anything that is not a return value:
        an exception from the cancel/flatten helper -- an unverifiable journal, an
        I/O error on the state file, a process that dies between the two calls --
        jumped over the assignment and left the leg in its normal running state, so
        the next tick placed a non-reduce-only top-up on a leg that had already
        decided to close (recheck finding R4).
        """
        coin = leg.coin
        leg.exit_pending = True
        leg.exit_reason = reason
        self._save_state()
        cancelled = self._cancel_all(
            coin, set(getattr(leg, "prev_active", {}) or {})
        )
        flattened = self._flatten(coin)
        if cancelled and flattened:
            return True
        self.logger.event(
            "grid_exit_pending", coin=coin, reason=reason,
            orders_cancelled=cancelled, position_flat=flattened,
        )
        return False

    def _retry_pending_grid_exit(self) -> None:
        """Continue an unconfirmed exit; never resume normal grid operation."""
        leg = self.grid_leg
        if leg is None or not leg.exit_pending:
            return
        reason = leg.exit_reason or "exit_pending"
        if self._attempt_grid_exit(leg, reason):
            log.info("grid exit confirmed on retry coin=%s reason=%s", leg.coin, reason)
            self.logger.event("grid_stop", coin=leg.coin, reason=reason)
            self.notifier.event("🛑 网格平仓", f"{leg.coin} 原因 {reason}（重试后确认）")
            self.grid_leg = None
            self._save_state()
            return
        self.account_safety_latched = True
        self.account_safety_reason = (
            f"{leg.coin} grid exit unconfirmed: reason={reason}"
        )
        self._save_state()

    def _stop_grid(self, reason: str, stop_price: float | None = None) -> None:
        self._require_account_control()
        if self.grid_leg is None:
            return
        leg = self.grid_leg
        coin = leg.coin
        if reason in {"disaster_stop", "early_stop", "liquidation_guard"}:
            self.grid_signal_cache[coin] = {
                "deploy": False,
                "reason": f"{reason}_until_next_decision",
                "scheduled_utc": self.grid_signal_cache.get(coin, {}).get("scheduled_utc"),
            }
        if reason == "disaster_stop":
            weeks = int(
                self.config.symbols[coin]["grid"].get("stop_cooldown_weeks", 0)
            )
            if stop_price is None:
                try:
                    ticker = self.execution.clients[coin].get_ticker()
                    stop_price = float(ticker.get("last") or ticker.get("mid") or leg.anchor)
                except Exception:  # noqa: BLE001
                    stop_price = leg.anchor
            self.last_grid_stop[coin] = {
                "at": self._now().isoformat(),
                "price": float(stop_price),
                "cooldown_until": (
                    leg.scheduled_end_at + timedelta(weeks=weeks)
                ).isoformat(),
            }
            self.grid_signal_cache[coin] = {
                "deploy": False,
                "reason": "disaster_stop_cooldown",
                "scheduled_utc": self.grid_signal_cache.get(coin, {}).get("scheduled_utc"),
            }
        if not self._attempt_grid_exit(leg, reason):
            self.logger.event("grid_stop_pending", coin=coin, reason=reason, detail="position_not_flat")
            self.notifier.error(
                "grid_loss_of_control",
                f"{coin} 灾难保护未完全确认（退出待定），保留状态：退出期间只允许撤单/减仓，"
                f"不再补网格单，并锁死新开仓",
            )
            self.account_safety_latched = True
            self.account_safety_reason = (
                f"{coin} grid exit unconfirmed: reason={reason}"
            )
            return
        log.info("stop grid %s reason=%s", coin, reason)
        self.logger.event("grid_stop", coin=coin, reason=reason)
        self.notifier.event("🛑 网格平仓", f"{coin} 原因 {reason}")
        self.grid_leg = None

    def _grid_stop_matches(
        self,
        coin: str,
        order: dict[str, Any],
        stop_price: float,
        entry_side: int,
        quantity: float,
    ) -> bool:
        """Whether a visible order is a usable stop for this inventory.

        Both sides compare the **normalized** expectation: the trigger we asked
        the venue for (`stop_price` is already the normalized price when it comes
        from the leg's persisted expectation) and a quantity that covers the live
        position. `reduce_only` is accepted unless the venue explicitly says
        `False`, which is the rule the trend's production confirmation uses:
        `normalize_order` yields `None` when the venue omits the field, and
        treating "omitted" as "not reduce-only" would re-arm an identical stop on
        every tick.
        """
        state = self.execution.states[coin]
        tick = float(state.symbol_info.get("tickSize") or 0.0)
        tolerance = max(tick / 2, 1e-12)
        order_stop = order.get("stop_price")
        order_qty = float(order.get("size") or 0.0)
        expected_side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        return bool(
            order_stop is not None
            and abs(float(order_stop) - float(stop_price)) <= tolerance
            and int(order.get("side") or 0) == expected_side
            and order.get("modifier") == 2
            and order.get("reduce_only") is not False
            and (order_qty <= 1e-12 or order_qty + 1e-12 >= quantity)
        )

    def _cancel_grid_stops(
        self, coin: str, orders: list[dict[str, Any]], reason: str
    ) -> bool:
        if not orders:
            return True
        confirmed = self._cancel_and_confirm_stop_orders(coin, orders)
        if not confirmed:
            # A stop that cannot be cancelled is not dangerous by itself (it is
            # reduce-only and covers the same position), but a replacement could
            # leave two triggers on one position, so say so out loud.
            self.logger.event(
                "grid_stop_cancel_unconfirmed", coin=coin, reason=reason,
                count=len(orders),
            )
            self.notifier.error(
                "grid_stop_cancel_unconfirmed",
                f"{coin} 旧网格保护单撤销未确认（{reason}，{len(orders)} 单），保留状态",
            )
        return confirmed

    @staticmethod
    def _reachable_adverse_inventory(
        quantity: float, open_orders: list[dict[str, Any]]
    ) -> float:
        """How large the position can become before anyone can react again.

        A stop covering `|net| + one level` assumes the process is alive to
        re-arm. If the machine is off, the grid's own rungs keep resting at the
        exchange and every one that *increases* the position can fill: the
        audit's K probe reached four units from a one-unit position with a stop
        covering two (finding F04). This is the bound that assumption was
        missing -- the current net plus every resting non-reduce-only order on
        the side that deepens it. Nothing re-places them while the process is
        gone, so one pass over the book is the whole reachable set.
        """
        if abs(quantity) < 1e-12:
            return 0.0
        increasing_side = SIDE_BUY if quantity > 0 else SIDE_SELL
        extra = 0.0
        for order in open_orders:
            if int(order.get("side") or 0) != increasing_side:
                continue
            if order.get("reduce_only") is True:
                continue
            identity = str(order.get("clOrdID") or "")
            if identity.startswith(GRID_STOP_PREFIX) or identity.startswith("wkg-sl-"):
                continue
            try:
                extra += abs(float(order.get("size") or 0.0))
            except (TypeError, ValueError):
                continue
        return abs(quantity) + extra

    def _pull_increase_orders(self, coin: str, quantity: float) -> int:
        """Cancel the resting orders that could deepen an unprotected position.

        The audit's remedy for a stop that cannot be confirmed: do not leave
        increase-capable orders unmanaged. Reducing orders stay (they can only
        shrink exposure), and normal reconciliation re-places the pulled rungs
        once protection is confirmed again.
        """
        try:
            orders = self.execution.get_open_orders_for(coin)
        except Exception as exc:  # noqa: BLE001
            self.logger.event(
                "grid_increase_pull_failed", coin=coin,
                error=f"{type(exc).__name__}: {exc}",
            )
            return 0
        increasing_side = SIDE_BUY if quantity > 0 else SIDE_SELL
        targets = [
            order for order in orders
            if int(order.get("side") or 0) == increasing_side
            and order.get("reduce_only") is not True
            and not str(order.get("clOrdID") or "").startswith(GRID_STOP_PREFIX)
        ]
        if not targets:
            return 0
        confirmed = self._cancel_grid_stops(coin, targets, reason="unprotected_increase")
        self.logger.event(
            "grid_increase_orders_pulled",
            coin=coin,
            count=len(targets),
            confirmed=bool(confirmed),
            side=increasing_side,
        )
        if not confirmed:
            self.notifier.error(
                "grid_increase_orders_unpulled",
                f"{coin} 保护未确认，且增仓方向挂单撤销未确认（{len(targets)} 单）：仓位仍可能变大",
            )
        return len(targets) if confirmed else 0

    def _grid_stop_outcome(self, coin: str, identity: str) -> str:
        """Whether the venue's terminal record justifies replacing an identity.

        `_grid_stop_fill_state` answers "did it execute?" and treats an absent
        history entry as "never executed", which is enough where the consequence is
        bounded. It is **not** enough to justify sending a *replacement*: an absent
        entry can also mean the venue has not caught up, so a replacement can
        duplicate a stop that is about to appear. Replacement therefore requires a
        terminal record with zero executed quantity and a terminal status --
        `FILLED`, `CANCELLED` or `UNKNOWN` is all this returns (recheck finding R5).
        """
        state = self.execution.states.get(coin)
        if state is None:
            return "UNKNOWN"
        try:
            terminal = state.client.order_history_by_clord_id(identity)
        except AmbiguousWriteError:
            return "UNKNOWN"
        except (AttributeError, SodexApiError):
            return "UNKNOWN"
        if not terminal:
            return "UNKNOWN"
        try:
            if float(terminal.get("executed_qty") or 0.0) > 1e-12:
                return "FILLED"
        except (TypeError, ValueError):
            return "UNKNOWN"
        status = str(terminal.get("status") or "").upper()
        if status in STOP_TERMINAL_NO_FILL_STATUSES:
            return "CANCELLED"
        return "UNKNOWN"

    @staticmethod
    def _forget_stop_attempts(leg: Any, identity: str | None) -> None:
        """Drop the retry budget of an identity the venue has finished with."""
        if identity:
            getattr(leg, "stop_unresolved_attempts", {}).pop(str(identity), None)

    def _grid_stop_fill_state(self, coin: str, identity: str) -> str:
        """`FILLED`, `NOT_FILLED` or `UNKNOWN` for a stop we sent.

        Executed quantity is the decisive field: a stop that is merely gone was
        cancelled, and one the history does not list never landed. The tri-state
        exists because the read can **fail**, and a failed read is not evidence of
        anything: the previous version returned `False` for both "the venue says
        this never executed" and "the venue did not answer", so a lost stop on flat
        inventory looked like an ordinary session end (recheck finding R2; the same
        conflation as R1 on the trade-history path).
        """
        state = self.execution.states.get(coin)
        if state is None:
            return "UNKNOWN"
        try:
            terminal = state.client.order_history_by_clord_id(identity)
        except AmbiguousWriteError:
            return "UNKNOWN"
        except (AttributeError, SodexApiError):
            return "UNKNOWN"
        if not terminal:
            # The history answered and does not list it: it never landed, or it
            # was cancelled. Either way nothing of ours is standing under that id.
            return "NOT_FILLED"
        try:
            return "FILLED" if float(terminal.get("executed_qty") or 0.0) > 1e-12 else "NOT_FILLED"
        except (TypeError, ValueError):
            return "UNKNOWN"

    def _grid_stop_filled(self, coin: str, identity: str) -> bool:
        """Whether the venue definitively reports our stop as executed.

        Kept as the boolean face of `_grid_stop_fill_state`; `UNKNOWN` is **not**
        a fill, and callers that must act on not-knowing use the tri-state.
        """
        return self._grid_stop_fill_state(coin, identity) == "FILLED"

    def _grid_stop_unprotected(self, coin: str, detail: str) -> None:
        """The venue stop could not be confirmed: latch, shout, pull, retry.

        Force-closing a healthy grid because one signed write failed would turn
        a transient API error into a trading decision, so the leg keeps running
        under the in-process check while the latch stops the *next* session from
        starting. The latch is sticky, exactly like every other protection
        failure in this engine: an operator has to look and clear it.

        What the leg may *not* do while unprotected is keep resting orders that
        can deepen the exposure: with no confirmed stop, a blackout would leave
        them to fill unattended (finding F04).
        """
        self.account_safety_latched = True
        self.account_safety_reason = f"grid_stop_unprotected:{coin}:{detail}"
        self.logger.event(
            "grid_stop_unprotected", coin=coin, detail=detail,
            account_safety_reason=self.account_safety_reason,
        )
        self.notifier.error(
            "grid_stop_unprotected",
            f"{coin} 交易所侧灾难止损未确认（{detail}）：已锁死新开仓并撤掉可增仓挂单，本 tick 后持续重试",
        )
        if getattr(self, "supports_venue_protection", False):
            try:
                position = self.execution.get_positions().get(coin) or {}
                quantity = float(position.get("quantity") or 0.0)
            except Exception:  # noqa: BLE001 - pulling is best effort; the latch stands
                return
            if abs(quantity) > 1e-12:
                self._pull_increase_orders(coin, quantity)

    def _ensure_grid_stop(self) -> None:
        """Keep exactly one reduce-only venue stop covering the grid's inventory.

        `docs/EXECUTION_SAFETY.md` refused to synthesize a grid stop because a
        neutral grid changes inventory quantity *and direction* as its orders
        fill, so a standing stop can be stale or on the wrong side. The
        construction here answers that objection rather than ignoring it:

        * **reduce-only**, so a stop can never open the opposite position;
        * **position-linked** — the trigger price comes from
          `_grid_exposure_stop()`, the same boundary the in-process disaster
          check uses, recomputed from the live net position every tick;
        * **over-covering** — quantity covers the inventory a blackout can reach
          (the live net plus every resting rung that could deepen it), not just
          the net plus one level, so a machine that is off cannot leave a
          position larger than its stop;
        * **confirmed** — a replacement must be observed standing (correct side,
          trigger within half a tick, reduce-only, quantity covering) before any
          previous stop is cancelled (make-before-break);
        * **fail-closed** — if it cannot be confirmed, new sessions latch off and
          the failure is reported every tick, never silently assumed, and the
          rungs that could deepen the position are pulled.

        Live only, and only on the venue execution layer: replay backends keep
        their previous behaviour so recorded backtests stay comparable.
        """
        self._require_account_control()
        leg = self.grid_leg
        if leg is None or not getattr(self, "supports_venue_protection", False):
            return
        coin = leg.coin
        if coin not in self.execution.states:
            return
        orders = self.execution.get_open_orders_for(coin)
        stops = [
            order for order in orders
            if str(order.get("clOrdID") or "").startswith(GRID_STOP_PREFIX)
        ]
        by_identity = {str(order.get("clOrdID") or ""): order for order in stops}

        pos = self.execution.get_positions().get(coin) or {}
        try:
            quantity = float(pos.get("quantity") or 0.0)
        except (TypeError, ValueError):
            quantity = 0.0
        stop_price = self._grid_exposure_stop(leg, quantity)
        if stop_price is None:
            # Flat inventory: a stop protects nothing, and a stale trigger left on a
            # flat account is noise the next session would inherit. But flat is also
            # exactly what a trigger leaves behind, so the session's own stops are
            # checked for a fill **before** any identity is cleared: clearing first
            # turned a real disaster stop into an ordinary session end, kept the grid
            # alive and left its remaining rungs to re-open the position (recheck
            # finding R2).
            suspect = [
                identity for identity in [leg.stop_identity, *leg.unresolved_stop_ids]
                if identity
            ]
            unreadable: list[str] = []
            for identity in dict.fromkeys(suspect):
                state_name = self._grid_stop_fill_state(coin, identity)
                if state_name == "FILLED":
                    self.logger.event(
                        "grid_native_stop_filled", coin=coin, stop=identity,
                        price=leg.stop_price, reason="flat_after_trigger",
                    )
                    fired_price = leg.stop_price
                    leg.unresolved_stop_ids = [
                        item for item in leg.unresolved_stop_ids if item != identity
                    ]
                    leg.stop_identity = None
                    leg.stop_price = None
                    leg.stop_quantity = None
                    self._stop_grid("disaster_stop", stop_price=fired_price)
                    return
                if state_name == "UNKNOWN":
                    unreadable.append(identity)
            if unreadable:
                # We cannot tell whether we were stopped out of this session. The
                # identity is kept so the next tick can ask again, and the leg is
                # treated as unprotected: latch, shout, and pull what could deepen a
                # book we no longer understand.
                leg.unresolved_stop_ids = list(dict.fromkeys(
                    [*leg.unresolved_stop_ids, *unreadable]
                ))
                self._grid_stop_unprotected(
                    coin, "flat_with_unreadable_stop_history:" + ",".join(unreadable)
                )
                return
            if stops:
                self._cancel_grid_stops(coin, stops, reason="flat_inventory")
            leg.stop_identity = None
            leg.stop_price = None
            leg.stop_quantity = None
            leg.unresolved_stop_ids = []
            leg.stop_unresolved_attempts = {}
            leg.stop_unresolved_replacements = 0
            return

        entry_side = SIDE_BUY if quantity > 0 else SIDE_SELL
        try:
            expected = self._protective_expectation(
                coin,
                entry_side=entry_side,
                stop_price=stop_price,
                quantity=abs(quantity) + max(0.0, float(leg.size_base or 0.0)),
            )
        except Exception as exc:  # noqa: BLE001 - unusable rules cannot be assumed away
            # Without the venue's own rounding rules the expectation cannot be
            # computed, so the stop cannot be verified either. Fail closed and
            # loudly rather than sending a stop that will be judged wrong.
            self._grid_stop_unprotected(
                coin, f"symbol_rules_unusable:{type(exc).__name__}:{exc}"
            )
            return
        expected_price = float(expected.get("stop_price") or stop_price)
        expected_qty = float(expected.get("quantity") or 0.0)

        # Ids we sent but could not confirm. They are resolved by observation,
        # never forgotten: an id that later shows up standing is adopted when it
        # is the stop we want and cancelled when it is not, and one that shows up
        # executed means the stop fired (audit finding F07).
        #
        # "Our own canonical, whose confirmation was delayed" and "a genuinely
        # foreign order" are different states and must not share a branch: the
        # first version cancelled its own stop as `unresolved_superseded` on the
        # very next tick and then went on trusting the pre-cancel snapshot, so the
        # position ended up with no protection at all (recheck finding R3).
        for identity in list(leg.unresolved_stop_ids):
            order = by_identity.get(identity)
            own_canonical = leg.stop_identity is not None and identity == leg.stop_identity
            if order is not None:
                if self._grid_stop_matches(
                    coin, order, expected_price, entry_side, abs(quantity)
                ):
                    if leg.stop_identity is None or own_canonical:
                        leg.stop_identity = identity
                        leg.unresolved_stop_ids.remove(identity)
                        attempts = getattr(leg, "stop_unresolved_attempts", {})
                        attempts[identity] = 0
                        leg.stop_unresolved_attempts = attempts
                        leg.stop_unresolved_replacements = 0
                        self.logger.event(
                            "grid_native_stop_adopted", coin=coin, stop=identity,
                            reason="delayed_confirmation" if own_canonical else "free_slot",
                        )
                        continue
                    # Our protection slot is taken by a different, usable stop; this
                    # one is a genuine duplicate and is cleaned up by the supersede
                    # path below.
                if own_canonical:
                    # Visible, ours, but not the protection this inventory needs
                    # (wrong trigger or cover). Leave it standing until its
                    # replacement is confirmed, and free the slot so that happens.
                    leg.stop_identity = None
                    continue
                leg.unresolved_stop_ids.remove(identity)
                self._forget_stop_attempts(leg, identity)
                self._cancel_grid_stops(coin, [order], reason="unresolved_superseded")
                continue
            fill_state = self._grid_stop_fill_state(coin, identity)
            if fill_state == "FILLED":
                self.logger.event(
                    "grid_native_stop_filled", coin=coin, stop=identity, price=leg.stop_price
                )
                fired_price = leg.stop_price
                leg.unresolved_stop_ids.remove(identity)
                self._forget_stop_attempts(leg, identity)
                leg.stop_identity = None
                leg.stop_price = None
                leg.stop_quantity = None
                self._stop_grid("disaster_stop", stop_price=fired_price)
                return
            if fill_state == "NOT_FILLED" and not own_canonical:
                # The venue answered: nothing of ours is standing, and this id is
                # not the protection we are relying on. It is resolved, not pending.
                leg.unresolved_stop_ids.remove(identity)
                self._forget_stop_attempts(leg, identity)

        canonical = by_identity.get(str(leg.stop_identity or ""))

        # A stop we placed and can no longer see either filled or was cancelled.
        # Only a fill ends the session; a terminal cancellation is re-armed below,
        # and an outcome the venue has not stated is observed again rather than
        # replaced (recheck finding R5).
        if leg.stop_identity and canonical is None:
            identity = str(leg.stop_identity)
            fill_state = self._grid_stop_fill_state(coin, identity)
            if fill_state == "FILLED":
                self.logger.event(
                    "grid_native_stop_filled", coin=coin, stop=identity,
                    price=leg.stop_price,
                )
                fired_price = leg.stop_price
                leg.stop_identity = None
                leg.stop_price = None
                leg.stop_quantity = None
                self._stop_grid("disaster_stop", stop_price=fired_price)
                return
            if identity not in leg.unresolved_stop_ids:
                leg.unresolved_stop_ids.append(identity)
            outcome = self._grid_stop_outcome(coin, identity)
            if outcome == "FILLED":
                # The history says it executed after all: the same ending as a fill
                # observed while the order was still listed.
                self.logger.event(
                    "grid_native_stop_filled", coin=coin, stop=identity,
                    price=leg.stop_price, reason="history_after_absence",
                )
                fired_price = leg.stop_price
                leg.unresolved_stop_ids.remove(identity)
                self._forget_stop_attempts(leg, identity)
                leg.stop_identity = None
                leg.stop_price = None
                leg.stop_quantity = None
                self._stop_grid("disaster_stop", stop_price=fired_price)
                return
            attempts = getattr(leg, "stop_unresolved_attempts", {})
            prior = attempts.get(identity)
            attempts[identity] = (prior or 0) + 1
            leg.stop_unresolved_attempts = attempts
            # `prior is None` means this process never tracked the identity: it came
            # back from a state file. `prior == 0` means we confirmed it standing
            # earlier. In both cases the venue's "no such order" is a definite
            # answer -- nothing of ours is standing -- and the inventory is
            # unprotected while we deliberate, so the replacement goes now. Only an
            # identity we sent and could not confirm is observed first (recheck R5).
            known_absent = fill_state == "NOT_FILLED" and (prior is None or prior == 0)
            if outcome == "CANCELLED" or known_absent:
                self.logger.event(
                    "grid_native_stop_missing", coin=coin, stop=identity,
                    history=fill_state,
                )
                self._forget_stop_attempts(leg, identity)
                leg.stop_identity = None
            elif attempts[identity] < STOP_UNRESOLVED_OBSERVATION_BUDGET:
                self.logger.event(
                    "grid_stop_outcome_pending", coin=coin, stop=identity,
                    history=fill_state, observations=attempts[identity],
                    budget=STOP_UNRESOLVED_OBSERVATION_BUDGET,
                )
                self._grid_stop_unprotected(
                    coin,
                    f"stop_outcome_pending:{identity}:"
                    f"{attempts[identity]}/{STOP_UNRESOLVED_OBSERVATION_BUDGET}:"
                    f"{fill_state}",
                )
                return
            elif len(leg.unresolved_stop_ids) >= STOP_UNRESOLVED_MAX_IDS:
                self.logger.event(
                    "grid_stop_unresolved_overflow", coin=coin,
                    unresolved=len(leg.unresolved_stop_ids),
                    limit=STOP_UNRESOLVED_MAX_IDS,
                )
                self._grid_stop_unprotected(
                    coin, f"unresolved_stop_overflow:{len(leg.unresolved_stop_ids)}"
                )
                return
            elif int(getattr(leg, "stop_unresolved_replacements", 0) or 0) >= (
                STOP_UNRESOLVED_MAX_REPLACEMENTS
            ):
                # Every identity we sent is unaccounted for and we have already
                # replaced the lost one as many times as is allowed: sending another
                # signed write makes a duplicate stop more likely, not protection
                # more likely. Latch and hand it to an operator (recheck R5).
                self.logger.event(
                    "grid_stop_unresolved_overflow", coin=coin,
                    replacements=int(leg.stop_unresolved_replacements),
                    limit=STOP_UNRESOLVED_MAX_REPLACEMENTS,
                )
                self._grid_stop_unprotected(
                    coin,
                    f"unresolved_stop_overflow:replacements="
                    f"{int(leg.stop_unresolved_replacements)}",
                )
                return
            else:
                leg.stop_unresolved_replacements = (
                    int(getattr(leg, "stop_unresolved_replacements", 0) or 0) + 1
                )
                self.logger.event(
                    "grid_stop_unresolved_replaced", coin=coin, stop=identity,
                    observations=attempts[identity], history=fill_state,
                    replacements=leg.stop_unresolved_replacements,
                )
                leg.stop_identity = None

        entry_side = SIDE_BUY if quantity > 0 else SIDE_SELL
        # Cover what a blackout can reach, not what the next tick would see
        # (audit finding F04): while this process is gone, the resting rungs on
        # the increasing side keep filling and nothing re-arms the stop.
        reachable = self._reachable_adverse_inventory(quantity, orders)
        expected = self._protective_expectation(
            coin,
            entry_side=entry_side,
            stop_price=stop_price,
            quantity=reachable + max(0.0, float(leg.size_base or 0.0)),
        )
        expected_price = float(expected.get("stop_price") or stop_price)
        expected_qty = float(expected.get("quantity") or 0.0)

        if canonical is not None and self._grid_stop_matches(
            coin, canonical, expected_price, entry_side, abs(quantity)
        ):
            # Stale protection is cleaned up independently of the canonical's
            # health: a previous cancel that never confirmed must not be
            # forgotten just because the replacement looks fine (F07).
            stale = [
                order for order in stops
                if str(order.get("clOrdID") or "") != str(leg.stop_identity or "")
            ]
            self._cancel_grid_stops(coin, stale, reason="superseded_retry")
            visible_cover = float(canonical.get("size") or 0.0)
            leg.stop_price = float(canonical.get("stop_price") or expected_price)
            leg.stop_quantity = visible_cover
            if visible_cover <= 1e-12 or visible_cover + 1e-12 >= expected_qty:
                return

        identity = f"{GRID_STOP_PREFIX}{coin}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
        # Record the intent BEFORE the write, so an unknown outcome leaves an
        # identity to reconcile instead of a new one on the next tick (F07).
        leg.stop_identity = identity
        leg.stop_price = expected_price
        leg.stop_quantity = expected_qty
        if identity not in leg.unresolved_stop_ids:
            leg.unresolved_stop_ids.append(identity)
        self._save_state()
        try:
            self.execution.place_stop_loss(
                coin,
                expected_price,
                quantity=expected_qty,
                entry_side=entry_side,
                cl_ord_id=identity,
            )
        except AmbiguousWriteError:
            # The write may have landed; confirmation is what decides, and the
            # identity above is already recorded either way.
            pass
        except SodexApiError as exc:
            if is_definitive_rejection(exc):
                leg.unresolved_stop_ids.remove(identity)
                leg.stop_identity = None
                leg.stop_price = None
                leg.stop_quantity = None
            self._grid_stop_unprotected(
                coin, f"place_failed:{type(exc).__name__}:{exc}"
            )
            return
        confirmation = self.execution.confirm_protective_stop(
            coin, identity, entry_side=entry_side, quantity=expected_qty
        )
        state_name = self._stop_confirmation_state(confirmation)
        if state_name == "TRIGGERED_FLAT":
            self.logger.event(
                "grid_native_stop_filled", coin=coin, stop=identity,
                reason="triggered_during_confirmation",
            )
            leg.stop_identity = None
            leg.stop_price = None
            leg.stop_quantity = None
            self._forget_stop_attempts(leg, identity)
            self._stop_grid("disaster_stop", stop_price=float(expected_price))
            return
        if state_name != "STANDING":
            attempts = getattr(leg, "stop_unresolved_attempts", {})
            attempts[identity] = attempts.get(identity, 0) + 1
            leg.stop_unresolved_attempts = attempts
            self._grid_stop_unprotected(coin, f"confirm={state_name}")
            return
        if identity in leg.unresolved_stop_ids:
            leg.unresolved_stop_ids.remove(identity)
        # Zero observations pending: this identity is confirmed, so if it later
        # vanishes the venue's "no such order" is a definite answer (see the
        # canonical-missing branch).
        attempts = getattr(leg, "stop_unresolved_attempts", {})
        attempts[identity] = 0
        leg.stop_unresolved_attempts = attempts
        leg.stop_unresolved_replacements = 0
        stale = [
            order for order in stops
            if str(order.get("clOrdID") or "") != identity
        ]
        self._cancel_grid_stops(coin, stale, reason="superseded")
        self.logger.event(
            "grid_native_stop_armed",
            coin=coin,
            stop=identity,
            price=float(expected_price),
            cover=expected_qty,
            inventory=quantity,
            superseded=len(stale),
        )

    def _pause(self, seconds: float) -> None:
        """Wait out a confirmation backoff.

        The backoff exists so a real exchange can acknowledge a signed write
        before the next observation. A deterministic in-process execution
        backend has no propagation latency to model, so a replay harness may
        replace this hook with a no-op. The observation sequence that actually
        decides confirmation is unchanged either way.

        Falls back to a real sleep when the instance was constructed without
        __init__ (tests build engines via __new__), so the default is always the
        production behavior.
        """
        getattr(self, "_pause_hook", time.sleep)(seconds)

    def _cancel_orders_by_prefix(
        self,
        coin: str,
        prefix: str,
        *,
        attempts: int = 6,
        stable_absent: int = 3,
        delay: float = 0.25,
    ) -> bool:
        """Cancel matching orders and require their stable exchange absence.

        A cancel response or exception is not authoritative for a signed write.
        The safety boundary is the subsequent exchange read: every order with the
        protected prefix must be absent for ``stable_absent`` observations.
        """
        state = self.execution.states[coin]
        try:
            orders = self.execution.get_open_orders_for(coin)
        except Exception as exc:  # noqa: BLE001
            self.logger.event(
                "cancel_failed",
                coin=coin,
                prefix=prefix,
                phase="list_before_cancel",
                error=f"{type(exc).__name__}: {exc}",
            )
            return False

        targets = [
            order for order in orders
            if str(order.get("clOrdID") or "").startswith(prefix)
        ]
        for order in targets:
            try:
                state.client.cancel_order(state.symbol_id, order)
            except Exception as exc:  # noqa: BLE001
                # The request may still have reached the exchange. Do not decide
                # from the exception; reconciliation below is authoritative.
                self.logger.event(
                    "cancel_failed",
                    coin=coin,
                    order=order.get("clOrdID"),
                    prefix=prefix,
                    error=f"{type(exc).__name__}: {exc}",
                )

        absent_observations = 0
        last_matching: list[str] = []
        for attempt in range(attempts):
            try:
                active = self.execution.get_open_orders_for(coin)
            except Exception as exc:  # noqa: BLE001
                absent_observations = 0
                if attempt + 1 == attempts:
                    self.logger.event(
                        "cancel_unconfirmed",
                        coin=coin,
                        prefix=prefix,
                        reason="open_order_read_failed",
                        error=f"{type(exc).__name__}: {exc}",
                    )
            else:
                last_matching = [
                    str(order.get("clOrdID") or order.get("orderID") or "")
                    for order in active
                    if str(order.get("clOrdID") or "").startswith(prefix)
                ]
                if not last_matching:
                    absent_observations += 1
                    if absent_observations >= stable_absent:
                        return True
                else:
                    absent_observations = 0
            if attempt + 1 < attempts and delay:
                self._pause(delay)

        self.logger.event(
            "cancel_unconfirmed",
            coin=coin,
            prefix=prefix,
            remaining=last_matching,
        )
        return False

    def _trend_cooldown_until(self, coin: str) -> datetime | None:
        """End of the 24h no-re-entry window for a stopped coin/side."""
        entry = self.last_trend_stop_utc.get(coin)
        if not entry or not entry.get("at"):
            return None
        try:
            at = datetime.fromisoformat(str(entry["at"]))
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None
        return at + timedelta(seconds=TREND_STOP_COOLDOWN_SECONDS)

    @staticmethod
    def _stop_confirmation_state(result: Any) -> str:
        state = getattr(result, "state", None)
        if state:
            return str(state)
        return "STANDING" if bool(result) else "UNKNOWN"

    def _protective_expectation(
        self,
        coin: str,
        *,
        entry_side: int,
        stop_price: float,
        quantity: float | None,
    ) -> dict[str, float | None]:
        """What the venue will actually hold for a protective stop we send.

        Send and confirm must share one expectation: the boundary rounds a sell's
        trigger up and a buy's down, and rounds quantities down, so confirming
        against the raw intent reports a correctly placed stop as a protection
        failure and emergency-flattens a healthy position (audit finding F03).
        The quantity is rounded *up* to the step first, so the venue's own
        rounding cannot drop it below the position it must cover.

        **Live only.** A deterministic simulator (the replay backend) stores
        exactly the order it is handed, so normalizing there would change the
        strategy a backtest measures without changing anything the venue does —
        the same boundary section 39 draws for the venue grid stop, and the
        reason F03 is verified against fakes and the venue rather than against a
        stored backtest.
        """
        if not getattr(self, "supports_venue_protection", False):
            return {
                "price": None,
                "stop_price": float(stop_price),
                "quantity": None if quantity is None else float(quantity),
            }
        state = self.execution.states[coin]
        rules = SymbolRules.from_metadata(
            state.symbol_info,
            reference_price=state.symbol_info.get("lastTradePrice")
            or state.symbol_info.get("markPrice"),
        )
        closing_side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        payload: dict[str, Any] = {
            "clOrdID": f"wkg-expect-{coin}",
            "modifier": 2,
            "side": closing_side,
            "type": TYPE_LIMIT,
            "timeInForce": TIF_GTC,
            "stopPrice": str(stop_price),
            "reduceOnly": True,
            "positionSide": POSITION_SIDE,
        }
        if quantity is not None:
            payload["quantity"] = str(quantity_covering(quantity, rules))
        expected = expected_normalized_order(payload, rules)
        if quantity is None:
            expected["quantity"] = None
        return expected

    def _stop_order_matches(self, coin: str, leg: TrendLeg, order: dict[str, Any]) -> bool:
        state = self.execution.states[coin]
        tick = float(state.symbol_info.get("tickSize") or 0.0)
        tolerance = max(tick / 2, 1e-12)
        stop_price = order.get("stop_price")
        order_qty = float(order.get("size") or 0.0)
        # Compare against the normalized expectation, recomputed from the leg's
        # own numbers when it was not persisted (a state file written by an
        # older build): "the price we asked for" is a property of the venue's
        # rules, not of the float we started with.
        expected = self._protective_expectation(
            coin, entry_side=leg.side, stop_price=leg.stop, quantity=leg.qty
        )
        expected_price = expected.get("stop_price") or leg.stop
        expected_qty = expected.get("quantity") or leg.qty
        # SODEX full-position TP/SL omits quantity; normalize_order represents
        # that as size==0. Treat it as covering the whole live position.
        quantity_covers = order_qty <= 1e-12 or order_qty + 1e-12 >= expected_qty
        expected_side = SIDE_SELL if leg.side == SIDE_BUY else SIDE_BUY
        return bool(
            stop_price is not None
            and abs(float(stop_price) - float(expected_price)) <= tolerance
            and int(order.get("side") or 0) == expected_side
            and order.get("modifier") == 2
            and order.get("reduce_only") is True
            and quantity_covers
        )

    def _cancel_and_confirm_stop_orders(
        self, coin: str, orders: list[dict[str, Any]]
    ) -> bool:
        if not orders:
            return True
        state = self.execution.states[coin]
        identities = set()
        identity_fn = getattr(self.execution, "_order_identity", None)
        for order in orders:
            identity = identity_fn(order) if identity_fn is not None else (
                ("clOrdID", str(order["clOrdID"])) if order.get("clOrdID") else None
            )
            if identity is not None:
                identities.add(identity)
            try:
                state.client.cancel_order(state.symbol_id, order)
            except Exception as exc:  # noqa: BLE001
                self.logger.event(
                    "cancel_failed", coin=coin, order=order.get("clOrdID"),
                    error=f"{type(exc).__name__}: {exc}",
                )
        # A non-empty cancel set without a stable exchange identity cannot be
        # positively reconciled. Never let an empty identity set turn into a
        # vacuous success (for example via all([]) == True).
        if not identities:
            return False
        confirm = getattr(self.execution, "confirm_order_identities_absent", None)
        if confirm is None:
            active = self.execution.get_open_orders_for(coin)
            active_identities = set()
            for order in active:
                identity = identity_fn(order) if identity_fn is not None else (
                    ("clOrdID", str(order["clOrdID"]))
                    if order.get("clOrdID")
                    else (
                        ("orderID", str(order["orderID"]))
                        if order.get("orderID") is not None
                        else None
                    )
                )
                if identity is not None:
                    active_identities.add(identity)
            return identities.isdisjoint(active_identities)
        return bool(confirm(coin, identities))

    def _confirm_exact_stop_set(
        self,
        coin: str,
        leg: TrendLeg,
        canonical_id: str,
        *,
        attempts: int = 6,
        stable: int = 3,
        delay: float = 0.25,
    ) -> bool:
        observations = 0
        for attempt in range(attempts):
            try:
                bot_stops = [
                    order for order in self.execution.get_open_orders_for(coin)
                    if str(order.get("clOrdID") or "").startswith("wkg-sl-")
                ]
            except Exception:  # noqa: BLE001
                observations = 0
            else:
                if (
                    len(bot_stops) == 1
                    and str(bot_stops[0].get("clOrdID") or "") == canonical_id
                    and self._stop_order_matches(coin, leg, bot_stops[0])
                ):
                    observations += 1
                    if observations >= stable:
                        return True
                else:
                    observations = 0
            if attempt + 1 < attempts and delay:
                self._pause(delay)
        return False

    def _record_triggered_stop(self, coin: str, side: int) -> None:
        self.last_trend_stop_utc[coin] = {
            "side": side,
            "at": self._now().isoformat(),
        }
        self.logger.event(
            "trend_stop", coin=coin,
            reason="native_sl_filled_during_confirmation",
        )
        self.notifier.event(
            "🛑 趋势平仓", f"{coin} 保护止损在确认期间已成交，仓位已确认归零",
        )
        if self.trend_leg is not None and self.trend_leg.coin == coin:
            self.trend_leg = None

    def _ensure_trend_stop(self, coin: str) -> None:
        """Enforce exactly one canonical protective stop."""
        self._require_account_control()
        leg = self.trend_leg
        if leg is None or self.dry_run:
            return
        orders = self.execution.get_open_orders_for(coin)
        sl_orders = [
            o for o in orders
            if str(o.get("clOrdID") or "").startswith("wkg-sl-")
        ]
        try:
            # Send and confirm the same normalized order (audit finding F03): the
            # venue rounds a sell's trigger up and quantities down, so the raw
            # intent is not what either side of this exchange is comparing.
            expected = self._protective_expectation(
                coin, entry_side=leg.side, stop_price=leg.stop, quantity=leg.qty
            )
            expected_price = float(expected.get("stop_price") or leg.stop)
            expected_qty = float(expected.get("quantity") or leg.qty)
            valid = sorted(
                (order for order in sl_orders if self._stop_order_matches(coin, leg, order)),
                key=lambda order: str(order.get("clOrdID") or ""),
            )
            canonical = valid[0] if valid else None
            stale = [order for order in sl_orders if order is not canonical]

            if canonical is None:
                # Make-before-break: keep every existing protective stop in
                # place until the replacement has been observed standing.
                stop_id = f"wkg-sl-{coin}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
                try:
                    self.execution.place_stop_loss(
                        coin, expected_price, quantity=expected_qty,
                        entry_side=leg.side, cl_ord_id=stop_id,
                    )
                except AmbiguousWriteError:
                    pass
                confirmation = self.execution.confirm_protective_stop(
                    coin, stop_id, entry_side=leg.side, quantity=expected_qty
                )
                confirmation_state = self._stop_confirmation_state(confirmation)
                if confirmation_state == "TRIGGERED_FLAT":
                    # The replacement itself closed the position; old reduce-only
                    # stops are now stale and are best-effort cleanup only.
                    self._cancel_and_confirm_stop_orders(coin, stale)
                    self._record_triggered_stop(coin, leg.side)
                    return
                if confirmation_state != "STANDING":
                    raise RuntimeError(f"protective stop state={confirmation_state}")
            else:
                stop_id = str(canonical["clOrdID"])
                confirmation = self.execution.confirm_protective_stop(
                    coin, stop_id, entry_side=leg.side, quantity=expected_qty
                )
                confirmation_state = self._stop_confirmation_state(confirmation)
                if confirmation_state == "TRIGGERED_FLAT":
                    self._cancel_and_confirm_stop_orders(coin, stale)
                    self._record_triggered_stop(coin, leg.side)
                    return
                if confirmation_state != "STANDING":
                    raise RuntimeError(f"protective stop state={confirmation_state}")

            # Only after a canonical stop is positively standing may legacy,
            # stale, or duplicate protection be removed.
            if not self._cancel_and_confirm_stop_orders(coin, stale):
                raise RuntimeError("stale/duplicate protective stops did not disappear stably")
            if not self._confirm_exact_stop_set(coin, leg, stop_id):
                recheck = self.execution.confirm_protective_stop(
                    coin, stop_id, entry_side=leg.side, quantity=expected_qty
                )
                if self._stop_confirmation_state(recheck) == "TRIGGERED_FLAT":
                    self._record_triggered_stop(coin, leg.side)
                    return
                # Say what was actually visible: "not confirmed" without the
                # observed set is the kind of message that costs an hour.
                self.logger.event(
                    "stop_set_unconfirmed",
                    coin=coin,
                    expected_stop_id=stop_id,
                    expected_price=expected_price,
                    expected_quantity=expected_qty,
                    observed=[
                        {
                            "clOrdID": order.get("clOrdID"),
                            "side": order.get("side"),
                            "stop_price": order.get("stop_price"),
                            "size": order.get("size"),
                            "modifier": order.get("modifier"),
                            "reduce_only": order.get("reduce_only"),
                        }
                        for order in self.execution.get_open_orders_for(coin)
                    ],
                )
                raise RuntimeError("exactly-one protective stop was not stably confirmed")
            self.logger.event(
                "stop_loss_replaced",
                coin=coin,
                stop=leg.stop,
                reason="missing" if canonical is None else "dedupe",
            )
        except Exception as exc:  # noqa: BLE001
            flattened = self._emergency_flatten_confirmed(coin, leg.side, leg.qty)
            if flattened:
                self.trend_leg = None
            else:
                self.account_safety_latched = True
                self.account_safety_reason = f"CRITICAL unprotected_position: {type(exc).__name__}: {exc}"
            self.logger.event(
                "stop_loss_place_failed",
                coin=coin,
                error=f"{type(exc).__name__}: {exc}",
                emergency_flatten=flattened,
            )
            self.notifier.error(
                "stop_loss_place_failed",
                f"{coin}: {type(exc).__name__}: {exc}",
            )

    def _emergency_flatten_confirmed(self, coin: str, side: int, quantity: float) -> bool:
        method = getattr(self.execution, "emergency_flatten_known", None)
        if method is not None:
            return bool(method(coin, side, quantity))
        return bool(self.execution.flatten_position(coin))

    def _recover_pending_trend_entry(self) -> None:
        pending = self.pending_trend_entry
        if not pending or self.dry_run:
            return
        phase = str(pending.get("phase") or "")
        if phase == "ENTRY_INTENT":
            self.pending_trend_entry = None
            return
        coin = str(pending["coin"])
        side = int(pending["side"])
        fill = None
        terminal_status = str(pending.get("entry_terminal_status") or "")
        if (
            terminal_status in {"FILLED", "EXPIRED", "CANCELED", "CANCELLED", "REJECTED"}
            and pending.get("actual_qty")
            and pending.get("actual_entry")
        ):
            fill = SimpleNamespace(
                quantity=float(pending["actual_qty"]),
                average_price=float(pending["actual_entry"]),
                terminal_status=terminal_status,
            )
        elif pending.get("entry_cl_ord_id"):
            fill = self.execution.reconcile_market_entry(
                coin, side, str(pending["entry_cl_ord_id"])
            )
        if fill is None:
            flattened = self._emergency_flatten_confirmed(
                coin, side, float(pending.get("requested_qty") or 0.0)
            )
            self.account_safety_latched = True
            self.account_safety_reason = (
                f"entry acknowledgement unresolved after restart: {coin}; "
                f"reduce_only_flatten_confirmed={flattened}"
            )
            self.logger.event(
                "entry_recovery_ambiguous", coin=coin, phase=phase,
                emergency_flatten=flattened,
            )
            if flattened:
                self.pending_trend_entry = None
            self._save_state()
            return
        if float(fill.quantity) <= 1e-12:
            self.logger.event(
                "trend_entry_no_fill", coin=coin,
                terminal_status=getattr(fill, "terminal_status", None),
            )
            self.pending_trend_entry = None
            self._save_state()
            return
        pending["entry_terminal_status"] = getattr(fill, "terminal_status", None)
        self._protect_confirmed_trend_fill(pending, fill.quantity, fill.average_price)

    def _reconcile_state_with_exchange(self) -> None:
        """After restart, trust the exchange over persisted state.

        This step NEVER closes anything: stale state must not be able to
        trigger a phantom close on startup (the 00:28 incident). We only
        align in-memory legs with reality, re-place a missing native
        stop-loss, clean up stale stop orders, and alert on positions we
        don't track.
        """
        try:
            self._recover_pending_trend_entry()
            positions = self.execution.get_positions()
        except Exception as exc:  # noqa: BLE001
            self.account_safety_latched = True
            self.account_safety_reason = f"restore_reconcile_failed: {type(exc).__name__}: {exc}"
            self.logger.event(
                "error",
                phase="restore_reconcile",
                error=f"{type(exc).__name__}: {exc}",
            )
            self.notifier.error(
                "restore_reconcile",
                f"启动核对失败：{type(exc).__name__}: {exc}",
            )
            return

        # ---- trend leg: only keep it when the exchange really holds it ----
        if self.trend_leg is not None:
            coin = self.trend_leg.coin
            pos = positions.get(coin) or {}
            qty = abs(float(pos.get("quantity") or 0.0))
            if qty < 1e-12:
                side = self.trend_leg.side
                self.last_trend_stop_utc[coin] = {
                    "side": side,
                    "at": self._now().isoformat(),
                }
                log.warning("restore: %s trend leg has no live position; drop stale leg", coin)
                self.logger.event("trend_restore_mismatch", coin=coin, reason="no_position")
                self.notifier.event(
                    "⚠️ 趋势状态已校正",
                    f"{coin} 重启后无实际仓位，已清除内存状态并冷却 24h",
                )
                self.trend_leg = None
            else:
                actual_side = SIDE_SELL if float(pos["quantity"]) < 0 else SIDE_BUY
                if actual_side != self.trend_leg.side:
                    log.warning(
                        "restore: %s side mismatch state=%s actual=%s; follow exchange",
                        coin,
                        self.trend_leg.side,
                        actual_side,
                    )
                    self.logger.event(
                        "trend_restore_mismatch",
                        coin=coin,
                        reason="side_mismatch",
                    )
                    self.notifier.event(
                        "⚠️ 趋势方向已校正",
                        f"{coin} 状态文件与实际持仓方向不一致，以实际为准",
                    )
                    self.trend_leg.side = actual_side
                    self.trend_leg.qty = qty
                    if pos.get("entry_price"):
                        self.trend_leg.entry = float(pos["entry_price"])
                self.trend_leg.qty = qty
                if pos.get("entry_price"):
                    self.trend_leg.entry = float(pos["entry_price"])
                self.logger.event("trend_restore_ok", coin=coin, qty=qty)
                try:
                    self._ensure_trend_stop(coin)
                except Exception as exc:  # noqa: BLE001
                    self.account_safety_latched = True
                    self.account_safety_reason = f"stop_loss_validation_failed: {coin}"
                    self.logger.event(
                        "error",
                        phase="ensure_stop_loss",
                        coin=coin,
                        error=f"{type(exc).__name__}: {exc}",
                    )

        # ---- grid leg: only keep it when position or orders still exist ----
        if self.grid_leg is not None:
            coin = self.grid_leg.coin
            pos = positions.get(coin) or {}
            qty = abs(float(pos.get("quantity") or 0.0))
            open_orders = self.execution.get_open_orders_for(coin)
            if qty < 1e-12 and not open_orders:
                log.warning("restore: %s grid leg has no position/orders; drop stale leg", coin)
                self.logger.event(
                    "grid_restore_mismatch",
                    coin=coin,
                    reason="no_position_no_orders",
                )
                self.grid_leg = None
            else:
                self.logger.event(
                    "grid_restore_ok",
                    coin=coin,
                    qty=qty,
                    open_orders=len(open_orders),
                )
                try:
                    self._reconcile_grid(initial=True)
                except Exception as exc:  # noqa: BLE001
                    self.logger.event(
                        "error",
                        phase="restore_reconcile_grid",
                        coin=coin,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                    self.notifier.error(
                        "restore_reconcile_grid",
                        f"{coin}: {type(exc).__name__}: {exc}",
                    )

        # ---- hygiene: stale protective orders are only stale when flat ----
        #
        # The order of these two steps is load-bearing (audit finding F02,
        # 2026-09-17). A missing or corrupt state file leaves every leg None
        # while the exchange may still hold a real position protected by a real
        # stop. Cancelling "orphan" stops first and *then* noticing the position
        # removes the last protection from a position nobody is managing, and the
        # safety latch does not bring it back -- it only blocks new entries.
        # Protection is therefore retained for any coin that still holds
        # inventory, and only a provably flat coin has its stops cleaned up.
        tracked = set()
        if self.grid_leg is not None:
            tracked.add(self.grid_leg.coin)
        if self.trend_leg is not None:
            tracked.add(self.trend_leg.coin)
        untracked_with_position = {
            coin
            for coin, pos in positions.items()
            if coin not in tracked
            and pos
            and abs(float(pos.get("quantity") or 0.0)) > 1e-12
        }
        for coin in self.execution.states:
            if coin in tracked:
                continue
            if coin in untracked_with_position:
                self.logger.event(
                    "protection_retained_untracked_position", coin=coin
                )
                log.error(
                    "restore: %s holds an untracked position; keeping its protective "
                    "orders so the exposure is not left naked",
                    coin,
                )
                continue
            for prefix in ("wkg-sl-", "wkg-gs-"):
                try:
                    self._cancel_orders_by_prefix(coin, prefix)
                except Exception as exc:  # noqa: BLE001
                    self.logger.event(
                        "error",
                        phase="restore_cancel_stale_protection",
                        coin=coin,
                        prefix=prefix,
                        error=f"{type(exc).__name__}: {exc}",
                    )

        # ---- alert on positions that belong to no leg ----
        for coin, pos in positions.items():
            if coin in tracked:
                continue
            if pos and abs(float(pos.get("quantity") or 0.0)) > 1e-12:
                self.account_safety_latched = True
                self.account_safety_reason = f"unmanaged position: {coin}"
                self.logger.event(
                    "unmanaged_position",
                    coin=coin,
                    quantity=pos.get("quantity"),
                )
                self.notifier.error(
                    "unmanaged_position",
                    f"{coin} 存在未跟踪仓位 {pos.get('quantity')}，已保留其保护单并要求人工接管；"
                    f"请人工确认（禁止直接撤掉该币种的 wkg-sl-/wkg-gs- 挂单）",
                )

    def _start_trend(self, coin: str, signal: dict[str, Any]) -> None:
        self._require_account_control()
        if self.grid_leg is not None or self.trend_leg is not None:
            return
        sig = signal.get("signal")
        if sig not in ("long", "short"):
            return
        if not self._entry_is_safe():
            return
        side = SIDE_BUY if sig == "long" else SIDE_SELL
        cooldown = self.last_trend_stop_utc.get(coin)
        if cooldown and cooldown.get("side") == side:
            until = self._trend_cooldown_until(coin)
            if until is not None and until > self._now():
                log.info(
                    "skip %s trend %s: stop cooldown until %s",
                    coin,
                    sig,
                    until.isoformat(),
                )
                self.logger.event(
                    "trend_skip",
                    coin=coin,
                    side=sig,
                    reason="stop_cooldown",
                    until_utc=until.isoformat(),
                )
                return
        positions = self.execution.get_positions()
        existing = positions.get(coin)
        if existing and abs(existing.get("quantity", 0.0)) > 1e-12:
            log.warning("skip %s trend: existing position", coin)
            self.logger.event("trend_skip", coin=coin, reason="existing_position")
            return
        equity = self.available_margin()
        if equity <= 0:
            log.warning("skip %s trend: no margin", coin)
            self.logger.event("trend_skip", coin=coin, reason="no_margin")
            self.notifier.error("no_margin_trend", f"{coin} 趋势开仓失败：可用保证金不足")
            return
        risk_pct = float(self.config.raw["trend_leg"]["risk"]["risk_per_trade"])
        atr_mult = float(self.config.raw["trend_leg"]["risk"]["stop_atr_mult"])
        atr = float(signal.get("atr") or 0.0)
        if atr <= 0:
            return
        entry = float(self.execution.clients[coin].get_ticker().get("last") or 0.0)
        if entry <= 0:
            return
        risk_cfg = self._risk_budget_config()
        raw_abs_cap = risk_cfg.get("trend_max_notional_usd")
        budget = trend_position_budget(
            equity=equity,
            entry=entry,
            atr=atr,
            risk_pct=risk_pct,
            stop_atr_mult=atr_mult,
            max_effective_leverage=float(
                risk_cfg.get(
                    "trend_max_effective_leverage",
                    DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE,
                )
            ),
            max_notional_usd=(float(raw_abs_cap) if raw_abs_cap is not None else None),
        )
        qty = budget.qty
        stop = entry - (1 if sig == "long" else -1) * atr_mult * atr
        # AUDIT §30.1: a trend leg enters at full size, so its stop distance compares directly with the
        # liquidation distance `1 / venue_leverage`. Measured over the entries of both target windows,
        # 0 of 81 would be preempted at 3x but 3 of 34 at 5x (widest stop 26.33 % against 20 %).
        guard = self._liquidation_guard_for(stop_move_pct=budget.stop_distance / entry)
        self.logger.event(
            "trend_risk_budget",
            coin=coin,
            side=sig,
            requested_qty=round(budget.requested_qty, 10),
            allowed_qty=round(budget.qty, 10),
            requested_notional=round(budget.requested_notional, 6),
            allowed_notional=round(budget.notional, 6),
            requested_risk_usd=round(budget.requested_risk_usd, 6),
            allowed_risk_usd=round(budget.risk_usd, 6),
            effective_leverage=round(budget.effective_leverage, 6),
            stop_distance=round(budget.stop_distance, 10),
            capped=budget.capped,
            cap_reason=budget.cap_reason,
            venue_leverage=guard.venue_leverage,
            stop_move_pct=round(guard.stop_move_pct, 6),
            liquidation_move_pct=round(guard.liquidation_move_pct, 6),
            loss_at_stop_over_margin=round(guard.loss_at_stop_over_margin, 6),
            safety_fraction=guard.safety_fraction,
            liquidation_guard_allowed=guard.allowed,
        )
        if not guard.allowed:
            # Fail closed: no position whose stop cannot be reached before liquidation.
            log.warning("skip %s trend %s: %s", coin, sig, guard.reason)
            self.logger.event(
                "trend_skip",
                coin=coin,
                side=sig,
                reason="liquidation_risk",
                venue_leverage=guard.venue_leverage,
                stop_move_pct=round(guard.stop_move_pct, 6),
                liquidation_move_pct=round(guard.liquidation_move_pct, 6),
                loss_at_stop_over_margin=round(guard.loss_at_stop_over_margin, 6),
                safety_fraction=guard.safety_fraction,
                scheduled_utc=signal.get("scheduled_utc"),
            )
            self.notifier.error(
                "trend_liquidation_risk",
                f"{coin} 趋势跳过：止损 {guard.stop_move_pct:.2%} 在 {guard.venue_leverage:g}x 下会先被强平"
                f"（占保证金 {guard.loss_at_stop_over_margin:.2f}，上限 {guard.safety_fraction:.2f}）",
            )
            return
        if self.dry_run:
            self.trend_leg = TrendLeg(coin, side, qty, entry, stop, equity, self._now())
            return
        entry_id = f"trend-entry-{coin}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
        self.pending_trend_entry = {
            "phase": "ENTRY_INTENT",
            "coin": coin,
            "side": side,
            "requested_qty": qty,
            "reference_entry": entry,
            "stop_distance": abs(entry - stop),
            "equity": equity,
            "started_at": self._now().isoformat(),
            "entry_cl_ord_id": entry_id,
            "entry_acknowledgement": "NOT_SENT",
        }
        self._save_state()
        self.pending_trend_entry.update(
            phase="ENTRY_SENT", entry_acknowledgement="UNKNOWN"
        )
        self._save_state()
        try:
            fill = self.execution.place_market_entry(coin, side, qty, entry_id)
        except AmbiguousWriteError as exc:
            try:
                fill = self.execution.reconcile_market_entry(coin, side, entry_id)
            except Exception:
                fill = None
            if fill is None:
                flattened = self._emergency_flatten_confirmed(coin, side, qty)
                self.account_safety_latched = True
                self.account_safety_reason = (
                    f"CRITICAL ambiguous trend entry: {coin}: {exc}; "
                    f"reduce_only_flatten_confirmed={flattened}"
                )
                self.logger.event(
                    "entry_acknowledgement_unknown", coin=coin,
                    clOrdID=entry_id, emergency_flatten=flattened,
                )
                self.notifier.error("ambiguous_trend_entry", f"{coin} 开仓结果无法确认，已锁死新开仓，请人工核对")
                if flattened:
                    self.pending_trend_entry = None
                self._save_state()
                raise RuntimeError(self.account_safety_reason) from exc
        except Exception as exc:
            # Only a *definitive* rejection proves nothing was accepted, and only
            # then may the persisted entry intent be dropped. Any other failure
            # leaves the write's outcome unknown: keep the intent, latch, and say
            # so, because treating it as a rejection is how a filled entry ends
            # up untracked and unprotected (audit finding F01).
            if is_definitive_rejection(exc):
                self.pending_trend_entry = None
                self._save_state()
                raise
            flattened = self._emergency_flatten_confirmed(coin, side, qty)
            self.account_safety_latched = True
            self.account_safety_reason = (
                f"CRITICAL trend entry outcome unknown: {coin}: "
                f"{type(exc).__name__}: {exc}; "
                f"reduce_only_flatten_confirmed={flattened}"
            )
            self.logger.event(
                "entry_outcome_unknown", coin=coin, clOrdID=entry_id,
                error=f"{type(exc).__name__}: {exc}", emergency_flatten=flattened,
            )
            self.notifier.error(
                "trend_entry_outcome_unknown",
                f"{coin} 开仓结果无法判定（非明确拒绝），已锁死新开仓，请人工核对",
            )
            if flattened:
                self.pending_trend_entry = None
            self._save_state()
            raise RuntimeError(self.account_safety_reason) from exc
        if fill is None:
            flattened = self._emergency_flatten_confirmed(coin, side, qty)
            self.account_safety_latched = True
            self.account_safety_reason = (
                f"CRITICAL entry fill not observable: {coin}; "
                f"reduce_only_flatten_confirmed={flattened}"
            )
            if flattened:
                self.pending_trend_entry = None
            self._save_state()
            raise RuntimeError(self.account_safety_reason)
        if float(fill.quantity) <= 1e-12:
            self.logger.event(
                "trend_entry_no_fill", coin=coin,
                terminal_status=getattr(fill, "terminal_status", None),
            )
            self.pending_trend_entry = None
            self._save_state()
            return
        self.pending_trend_entry["entry_terminal_status"] = getattr(
            fill, "terminal_status", None
        )
        self._protect_confirmed_trend_fill(self.pending_trend_entry, fill.quantity, fill.average_price)

    def _protect_confirmed_trend_fill(
        self,
        pending: dict[str, Any],
        actual_qty: float,
        actual_entry: float,
    ) -> None:
        coin = str(pending["coin"])
        side = int(pending["side"])
        distance = float(pending["stop_distance"])
        stop = actual_entry - distance if side == SIDE_BUY else actual_entry + distance
        pending.update(
            phase="FILL_RECONCILED",
            entry_acknowledgement="CONFIRMED_BY_FILL_OR_POSITION",
            actual_qty=actual_qty,
            actual_entry=actual_entry,
            stop=stop,
        )
        self._save_state()
        stop_id = str(pending.get("stop_cl_ord_id") or (
            f"wkg-sl-{coin}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
        ))
        pending.update(phase="STOP_SENT", stop_cl_ord_id=stop_id)
        self._save_state()
        started = datetime.fromisoformat(str(pending["started_at"]))
        candidate_leg = TrendLeg(
            coin, side, actual_qty, actual_entry, stop,
            float(pending["equity"]), started,
        )
        try:
            existing = self.execution.get_open_orders_for(coin)
            identity_visible = any(
                str(order.get("clOrdID") or "") == stop_id for order in existing
            )
            confirmation = None
            if identity_visible:
                confirmation = self.execution.confirm_protective_stop(
                    coin, stop_id, entry_side=side, quantity=actual_qty,
                    attempts=1, delay=0,
                )
            else:
                try:
                    self.execution.place_stop_loss(
                        coin,
                        stop,
                        quantity=actual_qty,
                        entry_side=side,
                        cl_ord_id=stop_id,
                    )
                except AmbiguousWriteError:
                    pass
                confirmation = self.execution.confirm_protective_stop(
                    coin, stop_id, entry_side=side, quantity=actual_qty
                )
            confirmation_state = self._stop_confirmation_state(confirmation)
            if confirmation_state == "TRIGGERED_FLAT":
                self._record_triggered_stop(coin, side)
                self.pending_trend_entry = None
                self._save_state()
                return
            if confirmation_state != "STANDING":
                raise RuntimeError(f"protective stop state={confirmation_state}")

            refreshed = self.execution.get_open_orders_for(coin)
            stale = [
                order for order in refreshed
                if str(order.get("clOrdID") or "").startswith("wkg-sl-")
                and str(order.get("clOrdID") or "") != stop_id
            ]
            if not self._cancel_and_confirm_stop_orders(coin, stale):
                raise RuntimeError("duplicate protective stops did not disappear stably")
            if not self._confirm_exact_stop_set(coin, candidate_leg, stop_id):
                recheck = self.execution.confirm_protective_stop(
                    coin, stop_id, entry_side=side, quantity=actual_qty
                )
                if self._stop_confirmation_state(recheck) == "TRIGGERED_FLAT":
                    self._record_triggered_stop(coin, side)
                    self.pending_trend_entry = None
                    self._save_state()
                    return
                raise RuntimeError("exactly-one protective stop was not stably confirmed")
        except Exception as exc:  # noqa: BLE001
            flattened = self._emergency_flatten_confirmed(coin, side, actual_qty)
            self.logger.event(
                "stop_loss_place_failed", coin=coin,
                error=f"{type(exc).__name__}: {exc}", emergency_flatten=flattened,
            )
            if flattened:
                self.pending_trend_entry = None
                self._save_state()
            else:
                self.account_safety_latched = True
                self.account_safety_reason = f"CRITICAL unprotected position and flatten unconfirmed: {coin}"
                self._save_state()
                self.notifier.error("unprotected_position", f"{coin} 止损与紧急平仓均未确认，请立即人工处理")
            raise RuntimeError(
                f"{coin} native stop placement failed; emergency_flatten={flattened}"
            ) from exc
        pending["phase"] = "STOP_CONFIRMED"
        self._save_state()
        self.trend_leg = candidate_leg
        pending["phase"] = "PROTECTED"
        self._save_state()
        self.pending_trend_entry = None
        self._save_state()
        side_name = "long" if side == SIDE_BUY else "short"
        self.logger.event(
            "trend_start", coin=coin, side=side_name, qty=actual_qty,
            entry=actual_entry, stop=stop,
        )
        self.notifier.event("📈 趋势开仓", f"{coin} {side_name} 数量 {actual_qty:.8f} 止损 {stop:.8f}")

    @staticmethod
    def _trend_should_exit(leg: TrendLeg, signal: dict[str, Any]) -> bool:
        if leg.side == SIDE_BUY:
            return bool(signal.get("exit_long"))
        return bool(signal.get("exit_short"))

    def _stop_trend(self, reason: str) -> None:
        self._require_account_control()
        if self.trend_leg is None:
            return
        coin = self.trend_leg.coin
        if not self.dry_run:
            if not self.execution.flatten_position(coin):
                self.logger.event("trend_stop_pending", coin=coin, reason=reason, detail="position_not_flat")
                self.notifier.error("trend_stop_pending", f"{coin} 平仓未确认，保留止损与策略状态")
                self.account_safety_latched = True
                self.account_safety_reason = f"{coin} trend close not confirmed"
                self._save_state()
                return
            # The native stop-loss must not survive the position: a stale SL
            # could later close a brand-new position at the old price. Treat
            # confirmed stop absence as part of the close transaction.
            if not self._cancel_orders_by_prefix(coin, "wkg-sl-"):
                self.logger.event(
                    "trend_stop_pending",
                    coin=coin,
                    reason=reason,
                    detail="stale_stop_not_confirmed_absent",
                )
                self.notifier.error(
                    "trend_stop_pending",
                    f"{coin} 已平仓但保护止损撤销未确认；保留策略状态并锁死新开仓",
                )
                self.account_safety_latched = True
                self.account_safety_reason = f"{coin} stale trend stop cancellation unconfirmed"
                self._save_state()
                return
        if reason in {"stop_loss", "liquidation_guard"}:
            self.last_trend_stop_utc[coin] = {
                "side": self.trend_leg.side,
                "at": self._now().isoformat(),
            }
        log.info("stop trend %s reason=%s", coin, reason)
        self.logger.event("trend_stop", coin=coin, reason=reason)
        self.notifier.event("🛑 趋势平仓", f"{coin} 原因 {reason}")
        self.trend_leg = None

    def tick(self) -> dict[str, Any]:
        """Legacy full-snapshot diagnostic path; never an account-mutating path."""
        if not self.dry_run:
            raise RuntimeError(
                "tick() is diagnostic-only; live execution must use low_freq_tick()"
            )
        snap = self._snapshot()
        snap["grid_slowvol_gate"] = self._attach_gate_history(snap)
        signals = evaluate_signals(snap, self._trend_lookbacks())
        grid_signals = {
            coin: signals[f"{coin}_grid"]
            for coin in ("BTC", "ETH", "SOL")
            if signals[f"{coin}_grid"].get("deploy") and self._grid_enabled(coin)
        }

        if self.grid_leg is not None:
            if self._now() >= self.grid_leg.scheduled_end_at:
                self._stop_grid("session_end")
            else:
                self._reconcile_grid()

        if grid_signals:
            if self.grid_leg is None:
                # FCFS: BTC > ETH > SOL in signal generation order.
                coin = next(c for c in ("BTC", "ETH", "SOL") if c in grid_signals)
                self._start_grid(coin, grid_signals[coin])
        elif self.trend_leg is None and self.grid_leg is None:
            for coin in ("BTC", "ETH", "SOL"):
                sig = signals["trend"][coin]
                if sig.get("signal") in ("long", "short"):
                    self._start_trend(coin, sig)
                    break
        elif self.trend_leg is not None:
            coin = self.trend_leg.coin
            sig = signals["trend"][coin]
            if self._trend_should_exit(self.trend_leg, sig):
                self._stop_trend("trend_exit")

        self._save_state()
        return self.status()

    def _evaluate_due_events(self) -> None:
        """Discover decisions, retry failures, and acknowledge only success.

        ``last_eval_utc`` is a discovery cursor, not a success marker.  Failed
        decisions stay in ``pending_decisions`` across ticks/restarts, so a
        transient data outage cannot permanently skip a weekly decision.
        """
        now = self._now()
        evaluated: list[dict[str, Any]] = []
        for kind, coin, scheduled in events_between(self.last_eval_utc, now):
            key = f"{kind}:{coin}"
            current = self.pending_decisions.get(key)
            if current is None or str(current.get("scheduled_utc", "")) < scheduled.isoformat():
                self.pending_decisions[key] = {
                    "kind": kind,
                    "coin": coin,
                    "scheduled_utc": scheduled.isoformat(),
                }
                if kind == "grid":
                    # Fail closed for new entries while the current session's
                    # decision is unresolved; do not reuse a stale true cache.
                    self.grid_signal_cache[coin] = {
                        "deploy": False,
                        "reason": "decision_pending",
                        "scheduled_utc": scheduled.isoformat(),
                    }
        self.last_eval_utc = now

        pending = sorted(
            list(self.pending_decisions.items()),
            key=lambda item: str(item[1].get("scheduled_utc", "")),
        )
        for key, event in pending:
            kind = str(event["kind"])
            coin = str(event["coin"])
            scheduled = datetime.fromisoformat(str(event["scheduled_utc"]))
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=timezone.utc)
            try:
                snap = self.guard.minimal_snapshot_for_event(
                    kind, coin, semantic_hourly_bars=self._semantic_hourly_bars()
                )
                if snap.get("data_status", {}).get("status") != "OK":
                    # The field is `decision_kind`, NOT `kind`: the logger's event NAME is its first
                    # positional argument, so a `kind=` field collided with it and this call raised
                    # TypeError on every execution -- the event never reached any log, and the caller's
                    # error handler swallowed it and retried the decision every minute. See logger.py.
                    self.logger.event(
                        "data_not_ready",
                        decision_kind=kind,
                        coin=coin,
                        scheduled_utc=scheduled.isoformat(),
                        status=snap.get("data_status"),
                    )
                    continue
                snap["decision_time"] = scheduled
                if kind == "grid" and coin == "ETH":
                    snap["grid_slowvol_gate"] = self._attach_gate_history(snap)
                if kind == "grid":
                    if coin == "BTC":
                        result = btc_signal(snap)
                    elif coin == "ETH":
                        result = eth_signal(snap)
                    else:
                        result = sol_signal(snap)
                    result["scheduled_utc"] = scheduled.isoformat()
                    self.grid_signal_cache[coin] = self._apply_grid_admission(coin, result)
                else:
                    self.trend_signal_cache = trend_signals(snap, self._trend_lookbacks())
                self.pending_decisions.pop(key, None)
                evaluated.append(
                    {
                        "kind": kind,
                        "coin": coin,
                        "scheduled_utc": scheduled.isoformat(),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                # This is the handler for a failed decision, so its own logging MUST NOT raise: with a
                # `kind=` field it did, and the resulting TypeError REPLACED the original exception, so
                # the real cause of a deferred decision was never recorded anywhere. Same collision as
                # the data_not_ready emit above; see logger.py.
                self.logger.event(
                    "decision_deferred",
                    decision_kind=kind,
                    coin=coin,
                    scheduled_utc=scheduled.isoformat(),
                    error=f"{type(exc).__name__}: {exc}",
                )
        if evaluated:
            self.logger.event(
                "decision_evaluated",
                count=len(evaluated),
                evaluated=evaluated,
                actual_utc=self._now().isoformat(),
            )

    def _monitor_once(self) -> dict[str, Any]:
        try:
            positions = self.execution.get_positions()
            active_coin = None
            if self.grid_leg is not None:
                active_coin = self.grid_leg.coin
            elif self.trend_leg is not None:
                active_coin = self.trend_leg.coin
            open_orders = (
                {active_coin: self.execution.get_open_orders_for(active_coin)}
                if active_coin is not None
                else {}
            )
            margin = self.available_margin()
            monitor = {
                "positions": positions,
                "open_order_count": {k: len(v) for k, v in open_orders.items()},
                "available_margin": round(margin, 2),
            }
            self.last_monitor = monitor
            if self.monitor_error_active:
                self.logger.event("monitor_recovered", phase="monitor")
                self.notifier.event("✅ 监控恢复", "SODEX 持仓/保证金接口已恢复")
                self.monitor_error_active = False
                self.monitor_error_last_log_at = 0.0
            return monitor
        except Exception as exc:  # noqa: BLE001
            now = time.time()
            if not self.monitor_error_active or now - self.monitor_error_last_log_at > 1800:
                self.logger.event("error", phase="monitor", error=f"{type(exc).__name__}: {exc}")
                self.notifier.error(
                    "monitor",
                    f"{type(exc).__name__}: {exc}",
                    dedup_seconds=1800,
                )
                self.monitor_error_active = True
                self.monitor_error_last_log_at = now
            return self.last_monitor

    def _risk_bars(self, coin: str, limit: int = 1500) -> pd.DataFrame:
        """Return closed 1m bars for a coin, preferring local simulated data."""
        if hasattr(self.guard, "risk_series"):
            return self.guard.risk_series(coin, self._now(), limit)
        local = getattr(self, "_sim_risk_bars", None)
        if local is not None and coin in local:
            return local[coin]
        info = self.config.symbols[coin]
        df = self.guard.fetch_closed_klines(
            info["binance_symbol"],
            "1m",
            limit=limit,
            before=self._now(),
        )
        return df

    def _check_risk(self) -> None:
        if self.grid_leg is None and self.trend_leg is None:
            return
        # The liquidation check runs FIRST: if the venue's liquidation price is nearer than the leg's own
        # stop, nothing else in this tick matters, because the stop cannot fire at all.
        self._check_liquidation_distance()
        if self.grid_leg is not None:
            self._check_grid_risk()
        if self.trend_leg is not None:
            self._check_trend_risk()

    def _leg_mark_price(self, leg: Any) -> float | None:
        try:
            bars = self._risk_bars(leg.coin)
        except Exception:  # noqa: BLE001
            return None
        if bars is None or bars.empty:
            return None
        try:
            return float(bars.sort_values("ts_utc")["close"].iloc[-1])
        except (KeyError, IndexError, TypeError, ValueError):
            return None

    @staticmethod
    def _grid_exposure_stop(leg: Any, quantity: float) -> float | None:
        """The grid stop boundary the open inventory is actually exposed to, or None when flat."""
        if abs(quantity) < 1e-12:
            return None
        lower = leg.anchor * (1 - leg.width / 2) * (1 - leg.disaster_stop)
        upper = leg.anchor * (1 + leg.width / 2) * (1 + leg.disaster_stop)
        return lower if quantity > 0 else upper

    def _check_liquidation_distance(self) -> None:
        """Close a leg whose venue liquidation price is closer than its own stop.

        The engine models no liquidation (§30.1 of the findings doc), so every backtest assumes the stop is
        reachable. In live trading the venue publishes `liquidation_price`, and when it is nearer than the
        leg's stop the stop can never fire: the exchange closes the position instead, at a price nobody
        chose. This asserts, for as long as the position is open, the invariant the entry guard relies on --
        a venue can raise margin requirements and the account's margin can shrink after entry.

        Silently skipped when the venue reports no liquidation price (the mock execution models none), and
        skipped while the grid is flat, since then there is no inventory to liquidate.
        """
        leg = self.grid_leg if self.grid_leg is not None else self.trend_leg
        if leg is None:
            return
        try:
            positions = self.execution.get_positions()
        except Exception:  # noqa: BLE001
            return
        pos = positions.get(leg.coin) or {}
        raw_liq = pos.get("liquidation_price")
        if raw_liq is None:
            return
        try:
            liquidation_price = float(raw_liq)
            quantity = float(pos.get("quantity") or 0.0)
        except (TypeError, ValueError):
            return
        if not math.isfinite(liquidation_price) or liquidation_price <= 0:
            return
        mark = self._leg_mark_price(leg)
        if mark is None or not math.isfinite(mark) or mark <= 0:
            return
        if self.grid_leg is not None:
            stop = self._grid_exposure_stop(leg, quantity)
            kind = "grid"
        else:
            stop = float(getattr(leg, "stop", 0.0) or 0.0)
            kind = "trend"
        if stop is None or stop <= 0:
            return
        distance_to_liquidation = abs(liquidation_price - mark) / mark
        distance_to_stop = abs(mark - stop) / mark
        if distance_to_liquidation >= distance_to_stop:
            return
        self.logger.event(
            "liquidation_guard",
            coin=leg.coin,
            leg_kind=kind,
            mark=mark,
            liquidation_price=liquidation_price,
            stop=stop,
            distance_to_liquidation=round(distance_to_liquidation, 6),
            distance_to_stop=round(distance_to_stop, 6),
        )
        self.notifier.error(
            "liquidation_guard",
            f"{leg.coin} 强平价 {liquidation_price:.4f} 比止损 {stop:.4f} 更近（"
            f"{distance_to_liquidation:.2%} vs {distance_to_stop:.2%}），立即平仓",
        )
        if self.grid_leg is not None:
            self._stop_grid("liquidation_guard", stop_price=mark)
        else:
            self._stop_trend("liquidation_guard")

    def _check_grid_risk(self) -> None:
        leg = self.grid_leg
        if leg is None:
            return
        bars = self._risk_bars(leg.coin)
        if bars.empty:
            return
        bars = bars.sort_values("ts_utc")
        close = float(bars["close"].iloc[-1])
        lower = leg.anchor * (1 - leg.width / 2)
        upper = leg.anchor * (1 + leg.width / 2)
        if close < lower * (1 - leg.disaster_stop) or close > upper * (1 + leg.disaster_stop):
            self._stop_grid("disaster_stop", stop_price=close)
            return
        if leg.min_hours is None:
            return
        if leg.rng72 <= 0 or leg.range_mult is None or leg.er_max is None:
            self.logger.event(
                "early_stop_unavailable",
                coin=leg.coin,
                reason="missing_frozen_parameters",
            )
            return
        elapsed_h = (self._now() - leg.started_at).total_seconds() / 3600.0
        if elapsed_h < leg.min_hours:
            return
        info = self.config.symbols[leg.coin]
        hourly = self.guard.fetch_closed_klines(
            info["binance_symbol"],
            "1h",
            limit=100,
            before=self._now(),
        ).copy()
        if hourly.empty:
            return
        hourly["ts_utc"] = pd.to_datetime(hourly["ts_utc"], utc=True)
        session_bars = hourly[hourly["ts_utc"] >= pd.Timestamp(leg.started_at)]
        if len(session_bars) < 2:
            return
        prices = session_bars["close"].astype(float)
        range_denominator = leg.anchor if leg.coin == "ETH" else prices.iloc[-1]
        realized_range = (
            float(session_bars["high"].max()) - float(session_bars["low"].min())
        ) / range_denominator
        log_rets = np.log(prices / prices.shift(1)).dropna()
        er = float(abs(log_rets.sum()) / log_rets.abs().sum()) if log_rets.abs().sum() > 0 else 0.0
        range_triggered = (
            realized_range > leg.rng72 * leg.range_mult
            if leg.coin == "ETH"
            else realized_range >= leg.rng72 * leg.range_mult
        )
        if range_triggered or er > leg.er_max:
            self._stop_grid("early_stop")

    def _check_trend_risk(self) -> None:
        leg = self.trend_leg
        if leg is None:
            return
        # If the exchange no longer holds the position, the native stop-loss
        # already filled (or it was flattened manually). Record the cooldown
        # and drop the leg; never issue a market close for a phantom position.
        position_verified = False
        try:
            pos = self.execution.get_positions().get(leg.coin) or {}
            position_verified = True
            if abs(float(pos.get("quantity") or 0.0)) < 1e-12:
                self.last_trend_stop_utc[leg.coin] = {
                    "side": leg.side,
                    "at": self._now().isoformat(),
                }
                log.warning(
                    "trend %s position gone on exchange; native SL likely filled",
                    leg.coin,
                )
                self.logger.event(
                    "trend_stop",
                    coin=leg.coin,
                    reason="native_sl_filled",
                )
                self.notifier.event(
                    "🛑 趋势平仓",
                    f"{leg.coin} 仓位已在交易所消失（原生止损成交或手动平仓）",
                )
                self.trend_leg = None
                return
        except Exception as exc:  # noqa: BLE001
            self.logger.event(
                "risk_state_unverified",
                coin=leg.coin,
                phase="position_check",
                error=f"{type(exc).__name__}: {exc}",
            )
        if position_verified and not self.dry_run:
            # A live position is not considered safely managed merely because a
            # local stop price exists. Reconfirm exactly one exchange-native stop
            # every steady-state risk tick; _ensure_trend_stop fails closed by
            # replacing protection or emergency-flattening/latching.
            self._ensure_trend_stop(leg.coin)
            if self.trend_leg is None:
                return
            leg = self.trend_leg
        # 1) Judge on SODEX's own price first (we trade on SODEX; Binance can
        #    deviate).  get_ticker returns last/bid/ask/mid.
        try:
            client = self.execution.clients.get(leg.coin)
            if client is not None:
                t = client.get_ticker()
                price = t.get("last") or t.get("mid")
                if price is not None:
                    if leg.side == SIDE_BUY and price <= leg.stop:
                        self._stop_trend("stop_loss")
                    elif leg.side == SIDE_SELL and price >= leg.stop:
                        self._stop_trend("stop_loss")
                    return
        except Exception:
            pass  # fall back to Binance bars below
        # 2) Fallback: Binance bars
        bars = self._risk_bars(leg.coin)
        if bars.empty:
            return
        bars = bars.copy()
        bars["ts_utc"] = pd.to_datetime(bars["ts_utc"], utc=True)
        bars = bars[bars["ts_utc"] >= pd.Timestamp(leg.started_at)]
        if bars.empty:
            return
        latest = bars.sort_values("ts_utc").iloc[-1]
        age = (pd.Timestamp(self._now()) - pd.Timestamp(latest["ts_utc"])).total_seconds()
        if age > 300:
            self.logger.event(
                "risk_data_stale",
                coin=leg.coin,
                source="binance_1m_fallback",
                age_seconds=int(age),
            )
            return
        # Only the latest post-entry closed bar is a safe fallback.  Looking
        # across pre-entry/history bars caused the 00:28 phantom stop incident.
        high = float(latest["high"])
        low = float(latest["low"])
        if leg.side == SIDE_BUY and low <= leg.stop:
            self._stop_trend("stop_loss")
        elif leg.side == SIDE_SELL and high >= leg.stop:
            self._stop_trend("stop_loss")

    def low_freq_tick(self) -> dict[str, Any]:
        try:
            self._evaluate_due_events()
        except Exception as exc:  # noqa: BLE001
            self.logger.event("error", phase="evaluate_due_events", error=f"{type(exc).__name__}: {exc}")
            self.notifier.error("evaluate_due_events", f"{type(exc).__name__}: {exc}")
        try:
            monitor = self._monitor_once()
        except Exception as exc:  # noqa: BLE001
            monitor = self.last_monitor
            self.last_monitor = monitor
            self.logger.event("error", phase="monitor", error=f"{type(exc).__name__}: {exc}")
            self.notifier.error("monitor", f"{type(exc).__name__}: {exc}")
        if self.grid_leg is not None:
            if self._now() >= self.grid_leg.scheduled_end_at:
                ending_coin = self.grid_leg.coin
                self._stop_grid("session_end")
                cached = self.grid_signal_cache.get(ending_coin, {})
                if not cached.get("scheduled_utc"):
                    self.grid_signal_cache[ending_coin] = {
                        "deploy": False,
                        "reason": "legacy_session_expired",
                    }
            else:
                try:
                    self._reconcile_grid()
                except Exception as exc:  # noqa: BLE001
                    coin = self.grid_leg.coin
                    self.logger.event("error", phase="reconcile_grid", coin=coin, error=f"{type(exc).__name__}: {exc}")
                    self.notifier.error("reconcile_grid", f"{coin}: {type(exc).__name__}: {exc}")
                # The venue stop is re-derived from the net inventory the
                # reconcile just produced, so a fill cannot leave the position
                # covered by a stale trigger for longer than one tick.
                try:
                    self._ensure_grid_stop()
                except Exception as exc:  # noqa: BLE001
                    coin = self.grid_leg.coin if self.grid_leg is not None else None
                    self.logger.event("error", phase="ensure_grid_stop", coin=coin, error=f"{type(exc).__name__}: {exc}")
                    self.notifier.error("ensure_grid_stop", f"{coin}: {type(exc).__name__}: {exc}")
                try:
                    self._check_risk()
                except Exception as exc:  # noqa: BLE001
                    coin = self.grid_leg.coin if self.grid_leg is not None else None
                    self.logger.event("error", phase="check_grid_risk", coin=coin, error=f"{type(exc).__name__}: {exc}")
                    self.notifier.error("check_grid_risk", f"{coin}: {type(exc).__name__}: {exc}")

        # A grid decision is only actionable for one source-bar interval. If a
        # different strategy occupied the pool longer than that, invalidate the
        # old decision before it can force-close a live trend or open late.
        self._expire_stale_grid_signals()

        # Risk handling may invalidate a cached deploy signal (notably
        # early_stop). Rebuild after risk checks so the same tick cannot reopen.
        grid_signals = self._deployable_grid_signals()

        if grid_signals:
            if self.grid_leg is None:
                coin = next(c for c in ("BTC", "ETH", "SOL") if c in grid_signals)
                self._start_grid(coin, grid_signals[coin])
        elif (
            self.trend_leg is None
            and self.grid_leg is None
            and "trend:ALL" not in self.pending_decisions
        ):
            for coin in ("BTC", "ETH", "SOL"):
                sig = self.trend_signal_cache.get(coin, {})
                if sig.get("signal") in ("long", "short"):
                    self._start_trend(coin, sig)
                    break
        elif self.trend_leg is not None:
            coin = self.trend_leg.coin
            sig = self.trend_signal_cache.get(coin, {})
            if self._trend_should_exit(self.trend_leg, sig):
                self._stop_trend("trend_exit")
            else:
                try:
                    self._check_risk()
                except Exception as exc:  # noqa: BLE001
                    self.logger.event("error", phase="check_trend_risk", coin=self.trend_leg.coin, error=f"{type(exc).__name__}: {exc}")
                    self.notifier.error("check_trend_risk", f"{self.trend_leg.coin}: {type(exc).__name__}: {exc}")

        result = {
            "ts_utc": self._now().isoformat(),
            "grid_leg": self.grid_leg.coin if self.grid_leg else None,
            "trend_leg": self.trend_leg.coin if self.trend_leg else None,
            "signal_cache": {
                "grid": self.grid_signal_cache,
                "trend": self.trend_signal_cache,
            },
            "monitor": monitor,
            "dry_run": self.dry_run,
        }
        self._save_state()
        return result

    def recommended_sleep_seconds(self) -> float:
        """Sleep less often when idle, but keep active-leg monitoring tight."""
        if self.grid_leg is not None or self.trend_leg is not None:
            return 120.0
        now = self._now()
        upcoming = next_decisions(now)
        if not upcoming:
            return 300.0
        next_time = upcoming[0][2]
        seconds = (next_time - now).total_seconds()
        if seconds <= 10:
            return 10.0
        return max(30.0, min(seconds, 300.0))
