"""SODEX execution layer for the live controller."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from weekend_grid_bot.config import Config as SodexConfig
from weekend_grid_bot.grid import build_range_weekly_grid, seed_orders
from weekend_grid_bot.sodex_client import (
    AmbiguousWriteError,
    SIDE_BUY,
    SIDE_SELL,
    SodexApiError,
    SodexClient,
    is_definitive_rejection,
)

from .execution_semantics import (
    EntryFill,
    ProtectiveStopConfirmation,
    ProtectiveStopState,
    TERMINAL_ORDER_STATUSES,
    aggregate_fills,
    reconcile_terminal_entry,
)


log = logging.getLogger("live_trading.execution")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PENDING_GRID_WRITES_PATH = os.path.join(ROOT, "output", "pending_grid_writes.json")


@dataclass
class ExecutionState:
    symbol: str
    client: SodexClient
    symbol_id: int
    symbol_info: dict[str, Any]
    active_grid: dict[str, Any] | None = None
    position_qty: float = 0.0


class SodexExecutionLayer:
    def __init__(self, live_cfg: Any):
        self.live_cfg = live_cfg
        self.clients: dict[str, SodexClient] = {}
        self.states: dict[str, ExecutionState] = {}
        self._client_order_seq = 0
        self._client_order_lock = threading.Lock()
        self._wrapped_place_orders: set[str] = set()
        self._pending_grid_lock = threading.RLock()
        self._pending_grid_journal_path = PENDING_GRID_WRITES_PATH
        self._pending_grid_writes: dict[str, dict[str, Any]] = {}
        self._pending_grid_loaded = False
        self._pending_grid_recovery_error: str | None = None
        self._ensure_pending_grid_state()
        for coin, info in live_cfg.symbols.items():
            sodex_cfg: SodexConfig = live_cfg.sodex_cfg(coin)
            client = SodexClient(sodex_cfg)
            self.clients[coin] = client

    def _next_livegrid_clord_id(self, coin: str) -> str:
        """Return a unique live-grid client ID even within one millisecond."""
        with self._client_order_lock:
            self._client_order_seq += 1
            seq = self._client_order_seq
        return f"livegrid-{coin}-{int(time.time() * 1000)}-{seq}"

    @staticmethod
    def _validated_pending_grid_payload(data: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(data, dict):
            raise ValueError("pending grid journal root must be a JSON object")
        validated: dict[str, dict[str, Any]] = {}
        for key, value in data.items():
            identity = str(key or "")
            if not identity or not isinstance(value, dict):
                raise ValueError("pending grid journal contains an invalid record")
            coin = str(value.get("coin") or "")
            order = value.get("order")
            if not coin or not isinstance(order, dict):
                raise ValueError(f"pending grid record {identity!r} is incomplete")
            if str(order.get("clOrdID") or "") != identity:
                raise ValueError(f"pending grid record {identity!r} has mismatched clOrdID")
            try:
                side = int(order.get("side") or 0)
                price = float(order.get("price") or 0.0)
                quantity = float(order.get("quantity") or 0.0)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"pending grid record {identity!r} has invalid order values") from exc
            if side not in (SIDE_BUY, SIDE_SELL) or price <= 0 or quantity <= 0:
                raise ValueError(f"pending grid record {identity!r} has unsafe order values")
            validated[identity] = {"coin": coin, "order": dict(order)}
        return validated

    def _ensure_pending_grid_state(self) -> None:
        """Load the durable ambiguous-write journal exactly once.

        A missing journal is a valid empty startup. An existing journal that
        cannot be read or validated is an UNKNOWN execution state and therefore
        fails closed: callers must not treat it as an empty set of pending writes.
        """
        if not hasattr(self, "_pending_grid_lock"):
            self._pending_grid_lock = threading.RLock()
        if not hasattr(self, "_pending_grid_journal_path"):
            self._pending_grid_journal_path = PENDING_GRID_WRITES_PATH
        if not hasattr(self, "_pending_grid_recovery_error"):
            self._pending_grid_recovery_error = None
        if getattr(self, "_pending_grid_loaded", False):
            return
        with self._pending_grid_lock:
            if getattr(self, "_pending_grid_loaded", False):
                return
            self._pending_grid_writes = {}
            self._pending_grid_recovery_error = None
            path = self._pending_grid_journal_path
            if not os.path.exists(path):
                self._pending_grid_loaded = True
                return
            try:
                with open(path, encoding="utf-8") as stream:
                    data = json.load(stream)
                self._pending_grid_writes = self._validated_pending_grid_payload(data)
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                self._pending_grid_recovery_error = (
                    f"pending grid journal exists but is not verifiable: "
                    f"{type(exc).__name__}: {exc}"
                )
                log.critical(self._pending_grid_recovery_error)
            self._pending_grid_loaded = True

    def grid_writes_blocked(self, coin: str | None = None) -> bool:
        """True when grid placement identities are unresolved or untrustworthy."""
        self._ensure_pending_grid_state()
        if self._pending_grid_recovery_error:
            return True
        if coin is None:
            return bool(self._pending_grid_writes)
        return any(
            str(record.get("coin") or "") == coin
            for record in self._pending_grid_writes.values()
        )

    def _assert_pending_grid_journal_healthy(self) -> None:
        self._ensure_pending_grid_state()
        if self._pending_grid_recovery_error:
            raise RuntimeError(self._pending_grid_recovery_error)

    def _persist_pending_grid_writes_locked(self) -> None:
        self._assert_pending_grid_journal_healthy()
        path = self._pending_grid_journal_path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as stream:
            json.dump(
                self._pending_grid_writes,
                stream,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)

    def _remember_pending_grid_writes(
        self, coin: str, orders: list[dict[str, Any]]
    ) -> None:
        if not orders:
            return
        self._assert_pending_grid_journal_healthy()
        with self._pending_grid_lock:
            for order in orders:
                identity = str(order.get("clOrdID") or "")
                if not identity:
                    continue
                self._pending_grid_writes[identity] = {
                    "coin": coin,
                    "order": dict(order),
                }
            self._persist_pending_grid_writes_locked()

    def _forget_pending_grid_writes(self, identities: set[str]) -> None:
        if not identities:
            return
        self._assert_pending_grid_journal_healthy()
        with self._pending_grid_lock:
            changed = False
            for identity in identities:
                if self._pending_grid_writes.pop(str(identity), None) is not None:
                    changed = True
            if changed:
                self._persist_pending_grid_writes_locked()

    def _pending_grid_orders_for(self, coin: str) -> dict[str, dict[str, Any]]:
        self._assert_pending_grid_journal_healthy()
        with self._pending_grid_lock:
            return {
                identity: dict(record)
                for identity, record in self._pending_grid_writes.items()
                if str(record.get("coin") or "") == coin
            }

    def _wrap_client_place_orders(self, coin: str, place_orders):
        """Finalize live-grid IDs and journal them before the exchange write."""

        def wrapped(symbol_id: int, orders: list[dict[str, Any]]) -> dict[str, Any]:
            normalized: list[dict[str, Any]] = []
            grid_orders: list[dict[str, Any]] = []
            for raw in orders:
                order = dict(raw)
                clord = str(order.get("clOrdID") or "")
                if clord.startswith("livegrid-"):
                    final_identity = self._next_livegrid_clord_id(coin)
                    order["clOrdID"] = final_identity
                    raw["clOrdID"] = final_identity
                    grid_orders.append(order)
                normalized.append(order)
            self._remember_pending_grid_writes(coin, grid_orders)
            identities = {
                str(order.get("clOrdID") or "")
                for order in grid_orders
                if order.get("clOrdID")
            }
            try:
                result = place_orders(symbol_id, normalized)
            except Exception as exc:
                if is_definitive_rejection(exc):
                    # The exchange refused the write before accepting it, so the
                    # identities provably do not exist and must not be replayed.
                    self._forget_pending_grid_writes(identities)
                # Anything else -- an ambiguous acknowledgement, or an
                # unexpected failure while reconciling one -- leaves the write's
                # outcome unknown. Keeping the journal entry is what stops the
                # next tick from placing a substitute for an order that may
                # already exist (audit finding F01).
                raise
            self._forget_pending_grid_writes(identities)
            return result

        return wrapped

    def connect(self, set_leverage: bool = False) -> None:
        for coin, client in self.clients.items():
            symbol_id, symbol_info = client.resolve_symbol_id()
            if coin not in self._wrapped_place_orders:
                client.place_orders = self._wrap_client_place_orders(coin, client.place_orders)
                self._wrapped_place_orders.add(coin)
            if set_leverage:
                client.set_leverage(symbol_id, self.live_cfg.leverage)
            self.states[coin] = ExecutionState(
                symbol=coin,
                client=client,
                symbol_id=symbol_id,
                symbol_info=symbol_info,
            )

    def available_margin(self, coin: str | None = None) -> float | None:
        if coin is None:
            coin = next(iter(self.clients))
        return self.clients[coin].available_margin()

    def get_positions(self) -> dict[str, dict[str, Any] | None]:
        out: dict[str, dict[str, Any] | None] = {}
        for coin, state in self.states.items():
            out[coin] = state.client.position_info(state.symbol_id)
        return out

    def get_open_orders(self) -> dict[str, list[dict[str, Any]]]:
        return {coin: self.get_open_orders_for(coin) for coin in self.states}

    def get_open_orders_for(self, coin: str) -> list[dict[str, Any]]:
        self._assert_pending_grid_journal_healthy()
        state = self.states[coin]
        payload = state.client.get_open_orders()
        orders = [
            state.client.normalize_order(x)
            for x in state.client._unwrap_list(payload)
        ]
        real_identities = {
            str(order.get("clOrdID") or "")
            for order in orders
            if order.get("clOrdID")
        }
        pending = self._pending_grid_orders_for(coin)
        resolved = set(pending).intersection(real_identities)
        if resolved:
            self._forget_pending_grid_writes(resolved)
        for identity, record in pending.items():
            if identity in real_identities:
                continue
            raw = record["order"]
            orders.append(
                {
                    "orderID": None,
                    "clOrdID": identity,
                    "side": int(raw["side"]),
                    "price": float(raw["price"]),
                    "size": float(raw["quantity"]),
                    "reduce_only": bool(raw.get("reduceOnly", False)),
                    "_ambiguous_pending": True,
                }
            )
        return orders

    def cancel_all_open_orders(self, coin: str) -> int:
        state = self.states[coin]
        normalized = self.get_open_orders_for(coin)
        cancelled = 0
        for order in normalized:
            try:
                state.client.cancel_order(state.symbol_id, order)
                identity = str(order.get("clOrdID") or "")
                if identity:
                    self._forget_pending_grid_writes({identity})
                cancelled += 1
            except SodexApiError as exc:
                log.warning("cancel %s order failed: %s", coin, exc)
        return cancelled

    @staticmethod
    def _order_identity(order: dict[str, Any]) -> tuple[str, str] | None:
        if order.get("clOrdID"):
            return ("clOrdID", str(order["clOrdID"]))
        if order.get("orderID") is not None:
            return ("orderID", str(order["orderID"]))
        return None

    def cancel_and_confirm_open_orders(
        self,
        coin: str,
        *,
        expected_clord_ids: set[str] | None = None,
        attempts: int = 6,
        stable_absent: int = 3,
        delay: float = 0.25,
    ) -> bool:
        """Cancel the captured set, then require the symbol book to be stably empty."""
        state = self.states[coin]
        try:
            initial = self.get_open_orders_for(coin)
        except SodexApiError:
            initial = []
        captured_clord_ids = {
            str(order.get("clOrdID") or "") for order in initial
        }
        for identity in expected_clord_ids or set():
            if identity and str(identity) not in captured_clord_ids:
                initial.append({"clOrdID": str(identity)})
        for order in initial:
            try:
                state.client.cancel_order(state.symbol_id, order)
                identity = str(order.get("clOrdID") or "")
                if identity:
                    self._forget_pending_grid_writes({identity})
            except SodexApiError as exc:
                log.warning("cancel %s order uncertain: %s", coin, exc)
        return self.confirm_order_identities_absent(
            coin,
            set(),
            attempts=attempts,
            stable_absent=stable_absent,
            delay=delay,
        )

    def confirm_order_identities_absent(
        self,
        coin: str,
        identities: set[tuple[str, str]],
        *,
        attempts: int = 6,
        stable_absent: int = 3,
        delay: float = 0.25,
    ) -> bool:
        absent_observations = 0
        for attempt in range(attempts):
            try:
                active = {
                    identity for order in self.get_open_orders_for(coin)
                    if (identity := self._order_identity(order)) is not None
                }
            except SodexApiError:
                absent_observations = 0
            else:
                confirmed_absent = (
                    identities.isdisjoint(active) if identities else not active
                )
                if confirmed_absent:
                    absent_observations += 1
                    if absent_observations >= stable_absent:
                        return True
                else:
                    absent_observations = 0
            if attempt + 1 < attempts and delay:
                time.sleep(delay)
        return False

    @staticmethod
    def _matching_trade_quantity(client: SodexClient, cl_ord_id: str) -> float:
        quantity, _ = aggregate_fills(cl_ord_id, client.recent_trades(limit=100))
        return float(quantity)

    def _confirm_flat_position(
        self,
        state: ExecutionState,
        *,
        close_cl_ord_id: str | None,
        requested_quantity: float | None,
        attempts: int = 6,
        stable_zero: int = 3,
        delay: float = 0.25,
    ) -> bool:
        zero_observations = 0
        for attempt in range(attempts):
            terminal = None
            if close_cl_ord_id:
                try:
                    terminal = state.client.order_history_by_clord_id(close_cl_ord_id)
                except (AttributeError, SodexApiError):
                    terminal = None
            try:
                position = state.client.position_info(state.symbol_id)
            except SodexApiError:
                zero_observations = 0
            else:
                is_zero = (
                    not position
                    or abs(float(position.get("quantity") or 0.0)) < 1e-12
                )
                if is_zero:
                    zero_observations += 1
                    terminal_qty = float((terminal or {}).get("executed_qty") or 0.0)
                    terminal_status = str((terminal or {}).get("status") or "")
                    if (
                        close_cl_ord_id
                        and requested_quantity is not None
                        and terminal_status in TERMINAL_ORDER_STATUSES
                        and terminal_qty + 1e-12 >= requested_quantity
                    ):
                        return True
                    if zero_observations >= stable_zero:
                        return True
                else:
                    zero_observations = 0
            if attempt + 1 < attempts and delay:
                time.sleep(delay)
        return False

    def flatten_position(self, coin: str) -> bool:
        state = self.states[coin]
        pos = None
        zero_observations = 0
        for attempt in range(3):
            try:
                pos = state.client.position_info(state.symbol_id)
            except SodexApiError:
                pos = None
                zero_observations = 0
                if attempt < 2:
                    time.sleep(0.25)
                continue
            if pos and abs(float(pos.get("quantity") or 0.0)) >= 1e-12:
                break
            zero_observations += 1
            if zero_observations >= 3:
                return True
            if attempt < 2:
                time.sleep(0.25)
        if not pos or abs(float(pos.get("quantity") or 0.0)) < 1e-12:
            return False
        qty = abs(pos["quantity"])
        side = SIDE_BUY if pos["quantity"] < 0 else SIDE_SELL
        identity = f"flatten-{coin}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
        submit_error: SodexApiError | None = None
        try:
            state.client.place_market_order(
                symbol_id=state.symbol_id,
                side=side,
                quantity=qty,
                reduce_only=True,
                cl_ord_id=identity,
            )
        except AmbiguousWriteError as exc:
            submit_error = exc
        except SodexApiError as exc:
            log.error("flatten %s was definitively rejected: %s", coin, exc)
            return False
        if self._confirm_flat_position(
            state,
            close_cl_ord_id=identity,
            requested_quantity=qty,
        ):
            return True
        log.error("flatten %s not confirmed: %s", coin, submit_error or "position still open")
        return False

    def emergency_flatten_known(
        self,
        coin: str,
        entry_side: int,
        quantity: float,
    ) -> bool:
        """Close a confirmed entry even while the position endpoint is lagging."""
        state = self.states[coin]
        close_side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        identity = f"flatten-{coin}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
        try:
            state.client.place_market_order(
                symbol_id=state.symbol_id,
                side=close_side,
                quantity=quantity,
                reduce_only=True,
                cl_ord_id=identity,
            )
        except AmbiguousWriteError:
            pass
        except SodexApiError:
            return False
        return self._confirm_flat_position(
            state,
            close_cl_ord_id=identity,
            requested_quantity=quantity,
        )

    def place_stop_loss(
        self,
        coin: str,
        stop_price: float,
        quantity: float | None = None,
        *,
        entry_side: int | None = None,
        cl_ord_id: str | None = None,
    ) -> dict[str, Any]:
        state = self.states[coin]
        if entry_side is None:
            pos = state.client.position_info(state.symbol_id) or {}
            entry_side = SIDE_SELL if float(pos.get("quantity") or 0.0) < 0 else SIDE_BUY
        side = SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
        return state.client.place_stop_loss(
            symbol_id=state.symbol_id,
            side=side,
            stop_price=stop_price,
            quantity=quantity,
            cl_ord_id=cl_ord_id,
        )

    def reconcile_market_entry(
        self,
        coin: str,
        entry_side: int,
        cl_ord_id: str,
        *,
        attempts: int = 6,
        delay: float = 0.25,
    ) -> EntryFill | None:
        """Wait for IOC terminal state, then resolve final cumulative execution."""
        state = self.states[coin]
        for attempt in range(attempts):
            try:
                terminal_order = state.client.order_history_by_clord_id(cl_ord_id)
            except (AttributeError, SodexApiError):
                terminal_order = None
            try:
                trades = [
                    trade for trade in state.client.recent_trades(limit=100)
                    if str(trade.get("clOrdID") or "") == cl_ord_id
                ]
            except SodexApiError:
                trades = []
            try:
                position = state.client.position_info(state.symbol_id)
            except SodexApiError:
                position = None
            signed_qty = float((position or {}).get("quantity") or 0.0)
            expected_sign = 1 if entry_side == SIDE_BUY else -1
            position_average = float((position or {}).get("entry_price") or 0.0)
            reconciled = reconcile_terminal_entry(
                client_order_id=cl_ord_id,
                requested_quantity=(terminal_order or {}).get("size") or 0,
                terminal_order=terminal_order,
                fills=trades,
                expected_position_sign=expected_sign,
                position_quantity=signed_qty,
                position_average_price=position_average,
            )
            if reconciled is not None:
                return reconciled
            if attempt + 1 < attempts and delay:
                time.sleep(delay)
        return None

    def place_market_entry(
        self,
        coin: str,
        entry_side: int,
        requested_quantity: float,
        cl_ord_id: str,
    ) -> EntryFill | None:
        state = self.states[coin]
        state.client.place_market_order(
            symbol_id=state.symbol_id,
            side=entry_side,
            quantity=requested_quantity,
            reduce_only=False,
            cl_ord_id=cl_ord_id,
        )
        try:
            return self.reconcile_market_entry(coin, entry_side, cl_ord_id)
        except SodexApiError as exc:
            raise AmbiguousWriteError(
                f"entry was sent but fill reconciliation failed: {cl_ord_id}: {exc}"
            ) from exc

    def confirm_protective_stop(
        self,
        coin: str,
        cl_ord_id: str,
        *,
        entry_side: int | None = None,
        quantity: float | None = None,
        attempts: int = 4,
        delay: float = 0.25,
    ) -> ProtectiveStopConfirmation:
        state = self.states[coin]
        for attempt in range(attempts):
            orders = self.get_open_orders_for(coin)
            expected_side = (
                SIDE_SELL if entry_side == SIDE_BUY else SIDE_BUY
            ) if entry_side is not None else None
            for order in orders:
                if str(order.get("clOrdID") or "") != cl_ord_id:
                    continue
                if order.get("modifier") != 2:
                    continue
                if order.get("reduce_only") is False:
                    continue
                if expected_side is not None and int(order.get("side") or 0) != expected_side:
                    continue
                order_qty = float(order.get("size") or 0.0)
                if (
                    quantity is not None
                    and order_qty > 1e-12
                    and order_qty + 1e-12 < quantity
                ):
                    continue
                return ProtectiveStopConfirmation(
                    ProtectiveStopState.STANDING.value, cl_ord_id
                )
            try:
                stop_trades = state.client.recent_trades(limit=100)
            except SodexApiError:
                stop_trades = []
            if any(str(trade.get("clOrdID") or "") == cl_ord_id for trade in stop_trades):
                flat = self._confirm_flat_position(
                    state,
                    close_cl_ord_id=cl_ord_id,
                    requested_quantity=quantity,
                    attempts=max(3, attempts - attempt),
                    delay=delay,
                )
                return ProtectiveStopConfirmation(
                    ProtectiveStopState.TRIGGERED_FLAT.value
                    if flat else ProtectiveStopState.TRIGGERED_POSITION_OPEN.value,
                    cl_ord_id,
                )
            if attempt + 1 < attempts and delay:
                time.sleep(delay)
        return ProtectiveStopConfirmation(
            ProtectiveStopState.UNKNOWN.value, cl_ord_id
        )

    def flatten_all(self) -> dict[str, bool]:
        out: dict[str, bool] = {}
        for coin in self.clients:
            cancelled = self.cancel_and_confirm_open_orders(coin)
            flattened = self.flatten_position(coin)
            out[coin] = cancelled and flattened
        return out

    def place_grid_orders(
        self,
        coin: str,
        anchor: float,
        width: float,
        levels: int,
        notional: float,
    ) -> list[dict[str, Any]]:
        state = self.states[coin]
        tick = float(state.symbol_info.get("tickSize") or 1.0)
        grid = build_range_weekly_grid(anchor, width, levels, tick)
        size_base = notional / max(1, levels)
        orders = []
        for s in seed_orders(grid, anchor, mode="neutral", skip_band=0.25):
            orders.append(
                {
                    "clOrdID": self._next_livegrid_clord_id(coin),
                    "modifier": 1,
                    "side": s.side,
                    "type": 1,
                    "timeInForce": 1,
                    "price": str(s.price),
                    "quantity": str(size_base / anchor),
                    "reduceOnly": False,
                    "positionSide": 1,
                }
            )
        if orders:
            result = state.client.place_orders(state.symbol_id, orders)
            return result.get("orders", [])
        return []