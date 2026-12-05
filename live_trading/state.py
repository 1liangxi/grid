"""Persist/restore in-memory live-engine state."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

from weekend_grid_bot.grid import build_range_weekly_grid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, "output", "live_state.json")
DRY_RUN_PATH = os.path.join(ROOT, "output", "dry_run_state.json")

log = logging.getLogger("live_trading.state")


def _fsync_directory(path: Path) -> None:
    """Best-effort directory sync after an atomic replace on POSIX."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        log.debug("directory open for fsync unavailable for %s: %s", path, exc)
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        # Some filesystems do not support fsync on directories. The file
        # itself has already been fsynced before replace, so do not turn a
        # durability enhancement into a false save failure after commit.
        log.debug("directory fsync unavailable for %s: %s", path, exc)
    finally:
        os.close(fd)


def _atomic_write_json(path: str | os.PathLike[str], payload: Any) -> None:
    """Durably write JSON through a same-directory temp file and replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
        _fsync_directory(target.parent)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_state(engine: Any, path: str = DEFAULT_PATH) -> None:
    from .engine import GridLeg, TrendLeg  # noqa: E402

    def leg_to_dict(leg: GridLeg | None) -> dict[str, Any] | None:
        if leg is None:
            return None
        return {
            "coin": leg.coin,
            "anchor": leg.anchor,
            "width": leg.width,
            "levels": leg.levels,
            "notional": leg.notional,
            "started_at": leg.started_at.isoformat(),
            "scheduled_end_at": leg.scheduled_end_at.isoformat(),
            "grid_levels": list(leg.grid.levels),
            "size_base": leg.size_base,
            "prev_active": leg.prev_active,
            "seeded": leg.seeded,
            "seed_pending_levels": list(leg.seed_pending_levels),
            "rng72": leg.rng72,
            "min_hours": leg.min_hours,
            "range_mult": leg.range_mult,
            "er_max": leg.er_max,
            "disaster_stop": leg.disaster_stop,
            "lock_levels": leg.lock_levels,
            "frozen_orders": leg.frozen_orders,
            # Persisted so a restart can tell "our venue stop is still standing"
            # from "it filled while we were down" instead of arming a second one.
            "stop_identity": leg.stop_identity,
            "stop_price": leg.stop_price,
            "stop_quantity": leg.stop_quantity,
            # Identities sent but never confirmed: without them a restart cannot
            # tell "the order never existed" from "it exists and we forgot"
            # (audit finding F07).
            "unresolved_stop_ids": list(leg.unresolved_stop_ids),
            # How many times each unresolved identity has been observed without a
            # terminal answer. Persisted so a crash loop cannot reset the budget and
            # keep minting replacement identities (recheck finding R5).
            "stop_unresolved_attempts": dict(
                getattr(leg, "stop_unresolved_attempts", {}) or {}
            ),
            # Replacements sent while nothing was ever confirmed standing.
            "stop_unresolved_replacements": int(
                getattr(leg, "stop_unresolved_replacements", 0) or 0
            ),
            # An exit that could not be confirmed must survive a restart,
            # otherwise the new process resumes placing grid orders on top of a
            # leg the previous process had already decided to close (F05).
            "exit_pending": leg.exit_pending,
            "exit_reason": leg.exit_reason,
        }

    def trend_to_dict(leg: TrendLeg | None) -> dict[str, Any] | None:
        if leg is None:
            return None
        return {
            "coin": leg.coin,
            "side": leg.side,
            "qty": leg.qty,
            "entry": leg.entry,
            "stop": leg.stop,
            "equity_at_entry": leg.equity_at_entry,
            "started_at": leg.started_at.isoformat(),
        }

    payload = {
        "grid_leg": leg_to_dict(engine.grid_leg),
        "trend_leg": trend_to_dict(engine.trend_leg),
        "grid_signal_cache": engine.grid_signal_cache,
        "trend_signal_cache": engine.trend_signal_cache,
        "last_trend_stop_utc": engine.last_trend_stop_utc,
        "last_grid_stop": engine.last_grid_stop,
        "pending_decisions": engine.pending_decisions,
        "last_eval_utc": engine.last_eval_utc.isoformat(),
        "monitor": getattr(engine, "last_monitor", {}),
        "account_safety_latched": getattr(engine, "account_safety_latched", False),
        "account_safety_reason": getattr(engine, "account_safety_reason", ""),
        "pending_trend_entry": getattr(engine, "pending_trend_entry", None),
        # Out-of-process liveness and identity. `heartbeat_utc` is a wall clock
        # stamp, not the simulated decision cursor in `last_eval_utc`: the
        # watchdog must be able to tell "this process stopped" from "this
        # process is up to date in replay time". `dry_run` is written so a
        # watchdog can never act on a state file that could not have traded.
        "heartbeat_utc": datetime.now(timezone.utc).isoformat(),
        "pid": os.getpid(),
        "dry_run": bool(getattr(engine, "dry_run", True)),
        "deployment": getattr(engine, "deployment", None),
    }
    _atomic_write_json(path, payload)


def _state_dict(value: Any, field: str, fallback: dict[str, Any]) -> dict[str, Any]:
    if value is None:
        return fallback
    if not isinstance(value, dict):
        raise TypeError(f"{field} must be an object")
    return value or fallback


def _state_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise TypeError(f"{field} must be a non-empty ISO timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _latch_state_restore_failure(engine: Any, exc: Exception) -> bool:
    engine.grid_leg = None
    engine.trend_leg = None
    engine.pending_trend_entry = None
    engine.account_safety_latched = True
    engine.account_safety_reason = (
        f"state_restore_failed:{type(exc).__name__}:{exc}"
    )
    log.error("persisted live-state restore failed closed: %s", engine.account_safety_reason)
    return False


def load_state(engine: Any, path: str = DEFAULT_PATH) -> bool:
    """Restore persisted state transactionally; invalid state latches new entries.

    The persisted file is treated as untrusted startup input.  We first parse and
    rebuild every value into local variables.  Only after the complete restore is
    valid do we publish it to ``engine``.  A corrupt/legacy/incompatible state file
    is preserved on disk for operator inspection and causes a sticky account-safety
    latch instead of a crash or partially-restored live engine.
    """
    from .engine import GridLeg, TrendLeg  # noqa: E402

    if not os.path.exists(path):
        return True

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise TypeError("state root must be an object")

        next_last_eval_utc = engine.last_eval_utc
        if data.get("last_eval_utc"):
            next_last_eval_utc = _state_datetime(data["last_eval_utc"], "last_eval_utc")

        next_grid_leg: GridLeg | None = None
        grid_raw = data.get("grid_leg")
        if grid_raw is not None:
            if not isinstance(grid_raw, dict):
                raise TypeError("grid_leg must be an object")
            coin = str(grid_raw["coin"])
            execution_state = engine.execution.states[coin]
            symbol_info = getattr(execution_state, "symbol_info", None)
            if not isinstance(symbol_info, dict):
                raise TypeError(f"execution state for {coin} has invalid symbol_info")
            tick = float(symbol_info.get("tickSize") or 1.0)
            anchor = float(grid_raw["anchor"])
            width = float(grid_raw["width"])
            levels = int(grid_raw["levels"])
            notional = float(grid_raw["notional"])
            size_base = float(grid_raw["size_base"])
            started_at = _state_datetime(grid_raw["started_at"], "grid_leg.started_at")
            scheduled_raw = grid_raw.get("scheduled_end_at")
            scheduled_end_at = (
                _state_datetime(scheduled_raw, "grid_leg.scheduled_end_at")
                if scheduled_raw
                else engine._grid_session_end(coin, {}, started_at)
            )
            rebuilt = build_range_weekly_grid(anchor, width, levels, tick)

            prev_active = _state_dict(
                grid_raw.get("prev_active"), "grid_leg.prev_active", {}
            )
            frozen_orders = _state_dict(
                grid_raw.get("frozen_orders"), "grid_leg.frozen_orders", {}
            )
            pending_levels_raw = grid_raw.get("seed_pending_levels") or []
            if not isinstance(pending_levels_raw, list):
                raise TypeError("grid_leg.seed_pending_levels must be a list")
            stop_identity_raw = grid_raw.get("stop_identity")
            if stop_identity_raw is not None and not isinstance(stop_identity_raw, str):
                raise TypeError("grid_leg.stop_identity must be a string or null")
            stop_price_raw = grid_raw.get("stop_price")
            if stop_price_raw is not None:
                stop_price_raw = float(stop_price_raw)
            stop_quantity_raw = grid_raw.get("stop_quantity")
            if stop_quantity_raw is not None:
                stop_quantity_raw = float(stop_quantity_raw)
            unresolved_raw = grid_raw.get("unresolved_stop_ids") or []
            if not isinstance(unresolved_raw, list) or not all(
                isinstance(value, str) for value in unresolved_raw
            ):
                raise TypeError("grid_leg.unresolved_stop_ids must be a list of strings")
            exit_reason_raw = grid_raw.get("exit_reason") or ""
            if not isinstance(exit_reason_raw, str):
                raise TypeError("grid_leg.exit_reason must be a string")
            exit_pending_raw = bool(grid_raw.get("exit_pending", False))
            attempts_raw = grid_raw.get("stop_unresolved_attempts") or {}
            if not isinstance(attempts_raw, dict):
                raise TypeError("grid_leg.stop_unresolved_attempts must be an object")
            attempts: dict[str, int] = {}
            for key, value in attempts_raw.items():
                try:
                    attempts[str(key)] = int(value)
                except (TypeError, ValueError) as exc:
                    raise TypeError(
                        "grid_leg.stop_unresolved_attempts values must be integers"
                    ) from exc
            replacements_raw = grid_raw.get("stop_unresolved_replacements", 0) or 0
            try:
                replacements = int(replacements_raw)
            except (TypeError, ValueError) as exc:
                raise TypeError(
                    "grid_leg.stop_unresolved_replacements must be an integer"
                ) from exc

            next_grid_leg = GridLeg(
                coin=coin,
                anchor=anchor,
                width=width,
                levels=levels,
                notional=notional,
                started_at=started_at,
                scheduled_end_at=scheduled_end_at,
                grid=rebuilt,
                size_base=size_base,
                prev_active=prev_active,
                seeded=bool(grid_raw.get("seeded", False)),
                seed_pending_levels=[int(value) for value in pending_levels_raw],
                rng72=float(grid_raw.get("rng72", 0.0) or 0.0),
                min_hours=grid_raw.get("min_hours"),
                range_mult=grid_raw.get("range_mult"),
                er_max=grid_raw.get("er_max"),
                disaster_stop=float(grid_raw.get("disaster_stop", 0.06) or 0.06),
                lock_levels=int(grid_raw.get("lock_levels", 0) or 0),
                frozen_orders=frozen_orders,
                stop_identity=stop_identity_raw,
                stop_price=stop_price_raw,
                stop_quantity=stop_quantity_raw,
                unresolved_stop_ids=[str(value) for value in unresolved_raw],
                stop_unresolved_attempts=attempts,
                stop_unresolved_replacements=replacements,
                exit_pending=exit_pending_raw,
                exit_reason=exit_reason_raw,
            )

        next_trend_leg: TrendLeg | None = None
        trend_raw = data.get("trend_leg")
        if trend_raw is not None:
            if not isinstance(trend_raw, dict):
                raise TypeError("trend_leg must be an object")
            next_trend_leg = TrendLeg(
                coin=str(trend_raw["coin"]),
                side=int(trend_raw["side"]),
                qty=float(trend_raw["qty"]),
                entry=float(trend_raw["entry"]),
                stop=float(trend_raw["stop"]),
                equity_at_entry=float(trend_raw["equity_at_entry"]),
                started_at=_state_datetime(
                    trend_raw["started_at"], "trend_leg.started_at"
                ),
            )

        next_grid_signal_cache = _state_dict(
            data.get("grid_signal_cache"),
            "grid_signal_cache",
            engine.grid_signal_cache,
        )
        next_trend_signal_cache = _state_dict(
            data.get("trend_signal_cache"),
            "trend_signal_cache",
            engine.trend_signal_cache,
        )
        next_last_trend_stop_utc = _state_dict(
            data.get("last_trend_stop_utc"), "last_trend_stop_utc", {}
        )
        next_last_grid_stop = _state_dict(
            data.get("last_grid_stop"), "last_grid_stop", {}
        )
        next_pending_decisions = _state_dict(
            data.get("pending_decisions"), "pending_decisions", {}
        )
        next_last_monitor = _state_dict(
            data.get("monitor"), "monitor", engine.last_monitor
        )
        next_pending_trend_entry = data.get("pending_trend_entry")
        if next_pending_trend_entry is not None and not isinstance(
            next_pending_trend_entry, dict
        ):
            raise TypeError("pending_trend_entry must be an object or null")
        next_safety_latched = bool(data.get("account_safety_latched", False))
        next_safety_reason = str(data.get("account_safety_reason") or "")
    except Exception as exc:  # noqa: BLE001 - persisted startup input must fail closed
        return _latch_state_restore_failure(engine, exc)

    engine.last_eval_utc = next_last_eval_utc
    engine.grid_leg = next_grid_leg
    engine.trend_leg = next_trend_leg
    engine.grid_signal_cache = next_grid_signal_cache
    engine.trend_signal_cache = next_trend_signal_cache
    engine.last_trend_stop_utc = next_last_trend_stop_utc
    engine.last_grid_stop = next_last_grid_stop
    engine.pending_decisions = next_pending_decisions
    engine.last_monitor = next_last_monitor
    engine.account_safety_latched = next_safety_latched
    engine.account_safety_reason = next_safety_reason
    engine.pending_trend_entry = next_pending_trend_entry
    return True


def clear_account_safety_latch_if_clean(
    execution: Any,
    path: str = DEFAULT_PATH,
) -> tuple[bool, str]:
    """Clear the sticky live-entry safety latch only after a clean exchange read.

    This is intentionally an explicit recovery operation. Normal ticks never
    auto-clear a previously latched account because a transiently clean read is
    not sufficient operator intent to resume new entries.
    """
    state_file = Path(path)
    if not state_file.is_file():
        return False, "state_file_missing"
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"state_file_unreadable:{type(exc).__name__}"
    if not bool(data.get("account_safety_latched", False)):
        return True, "already_clear"

    try:
        positions = execution.get_positions()
        orders = execution.get_open_orders()
    except Exception as exc:  # noqa: BLE001 - recovery must fail closed
        return False, f"exchange_state_unavailable:{type(exc).__name__}:{exc}"
    if not isinstance(positions, dict) or not isinstance(orders, dict):
        return False, "exchange_state_invalid_shape"

    tracked = set()
    for key in ("grid_leg", "trend_leg"):
        leg = data.get(key)
        if isinstance(leg, dict) and leg.get("coin"):
            tracked.add(str(leg["coin"]))

    unmanaged_positions = [
        coin
        for coin, pos in positions.items()
        if coin not in tracked
        and isinstance(pos, dict)
        and abs(float(pos.get("quantity") or 0.0)) > 1e-12
    ]
    unknown_orders = [
        coin
        for coin, coin_orders in orders.items()
        if coin not in tracked and bool(coin_orders)
    ]
    if unmanaged_positions or unknown_orders:
        return (
            False,
            f"unmanaged_positions={unmanaged_positions}, unknown_orders={unknown_orders}",
        )

    data["account_safety_latched"] = False
    data["account_safety_reason"] = ""
    _atomic_write_json(state_file, data)
    return True, "cleared_after_clean_exchange_check"
