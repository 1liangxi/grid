"""Weekend grid bot main loop.

Session model (Asia/Shanghai):
  deploy at SESSION_START_HOUR on SESSION_DAYS, flatten at SESSION_END_HOUR.
Phases: idle -> active -> (stopped) -> flattening -> done.
DRY_RUN=1 logs intents only; live requires LIVE_CONFIRM=YES.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import argparse
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from uuid import uuid4

from .config import Config, load_config
from .dashboard import Dashboard
from . import grid as gridmod
from . import risk as riskmod
from .ledger import EventsLog, SessionLedger
from .notify import Notifier
from .process_lock import acquire_pid_file_lock
from .sodex_client import AmbiguousWriteError, SIDE_BUY, SIDE_SELL, SodexApiError, SodexClient
from .state import StateStore, default_state

CN_TZ = timezone(timedelta(hours=8))
HOURLY_FUNDING_BASELINE = 0.0000125  # SODEX interest-only baseline

log = logging.getLogger("weekend_grid.bot")


def setup_logging(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("weekend_grid")
    root.setLevel(logging.DEBUG)
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s %(message)s")
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(fmt)
    file_handler = RotatingFileHandler(data_dir / "bot.log", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)
    root.addHandler(console)
    root.addHandler(file_handler)


def acquire_lock(data_dir: Path) -> Path:
    return acquire_pid_file_lock(data_dir / "bot.pid")


def touch_heartbeat(data_dir: Path) -> None:
    (data_dir / "heartbeat").write_text(str(int(time.time())), encoding="utf-8")


def next_session_boundaries(
    now: datetime,
    days: list[int],
    start_hour: int,
    end_hour: int,
    span_days: int = 2,
) -> tuple[datetime, datetime]:
    """Return the (start, end) of the session covering `now`, or the next future one.

    - span_days == 1: every day in `days` starts its own session (daily mode).
    - span_days > 1: only the first day of a consecutive block starts a session,
      which then spans `span_days` calendar days (e.g. Sat+Sun -> Mon 00:00).
    """

    def valid_start(d) -> bool:
        if d.weekday() not in days:
            return False
        if span_days > 1:
            prev = (d - timedelta(days=1)).weekday()
            if prev in days:
                return False
        return True

    def session_for(d):
        start = datetime(d.year, d.month, d.day, start_hour, tzinfo=CN_TZ)
        end = datetime(d.year, d.month, d.day, end_hour, tzinfo=CN_TZ) + timedelta(days=span_days)
        return start, end

    # 1) ongoing session covering `now` (allows mid-session start / catch-up)
    for offset in range(-(span_days + 1), 9):
        d = (now + timedelta(days=offset)).date()
        if not valid_start(d):
            continue
        start, end = session_for(d)
        if start <= now < end:
            return start, end
    # 2) earliest future session
    for offset in range(0, 9 + span_days):
        d = (now + timedelta(days=offset)).date()
        if not valid_start(d):
            continue
        start, end = session_for(d)
        if end > now:
            return start, end
    raise RuntimeError("找不到下一个会话时间")


def weekly_boundaries(now: datetime, eval_day: int = 0, eval_hour: int = 0) -> tuple[datetime, datetime]:
    """eval_day/eval_hour CN (default Monday 00:00) -> next same boundary."""
    days_ahead = (eval_day - now.weekday()) % 7
    boundary = (now + timedelta(days=days_ahead)).replace(
        hour=eval_hour, minute=0, second=0, microsecond=0
    )
    if boundary > now:
        boundary -= timedelta(days=7)
    while boundary + timedelta(days=7) <= now:
        boundary += timedelta(days=7)
    return boundary, boundary + timedelta(days=7)


def next_monday_after(now: datetime, eval_day: int = 0, eval_hour: int = 0) -> datetime:
    """The next eval boundary strictly after `now` (used for stop cooldown)."""
    days_ahead = (eval_day - now.weekday()) % 7
    boundary = (now + timedelta(days=days_ahead)).replace(
        hour=eval_hour, minute=0, second=0, microsecond=0
    )
    if boundary <= now:
        boundary += timedelta(days=7)
    return boundary


def session_key(start: datetime) -> str:
    return start.strftime("%Y%m%d-%H%M")


def immediate_session_end(now: datetime, duration_hours: float, end_hour: int) -> datetime:
    """End of an immediately-started session:
    now + duration if duration > 0, otherwise the next occurrence of end_hour."""
    if duration_hours > 0:
        return now + timedelta(hours=duration_hours)
    end = datetime(now.year, now.month, now.day, end_hour, tzinfo=CN_TZ)
    if end <= now:
        end += timedelta(days=1)
    return end


class WeekendGridBot:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.client = SodexClient(cfg)
        self.store = StateStore(cfg.data_dir / "state.json")
        self.state = self.store.load()
        self._merge_session_override()
        self.events = EventsLog(
            cfg.data_dir / "events.jsonl",
            db_path=cfg.data_dir / "events.db",
        )
        self.ledger = SessionLedger(cfg.data_dir / "sessions.jsonl")
        self.notifier = Notifier(cfg.wechat_webhook, cfg.proxy_url)
        self.dashboard = Dashboard(cfg.dashboard_port)
        self.symbol_id: int = 0
        self.symbol_info: dict[str, Any] = {}
        self.tick_size: float = 1.0
        self.session_start: datetime | None = None
        self.session_end: datetime | None = None
        self.phase = "idle"
        self.running = True
        self.maintenance = False
        self._consecutive_errors = 0
        self._last_funding_hour: str | None = None
        self._exit_flatten = False
        self._last_margin_alert = 0.0
        self._last_pos_qty: float | None = None

    def _merge_session_override(self) -> None:
        """Backfill the persisted session window for sessions started before
        session_start_ms/session_end_ms were stored (e.g. a long --start-now
        run). The values are merged into memory now and get persisted on the
        next state save, so the override file is only needed once."""
        deployed_at = self.state.get("deployed_at_ms") or 0
        if not self.state.get("seeded") or not deployed_at:
            return
        if self.state.get("session_end_ms"):
            return
        ov = self.cfg.data_dir / "session_override.json"
        if not ov.exists():
            return
        try:
            data = json.loads(ov.read_text(encoding="utf-8"))
            start_ms = int(data.get("session_start_ms") or 0)
            end_ms = int(data.get("session_end_ms") or 0)
            if end_ms > start_ms > 0 and start_ms <= deployed_at < end_ms:
                self.state["session_start_ms"] = start_ms
                self.state["session_end_ms"] = end_ms
                log.info("已从 session_override.json 恢复会话窗口 %s -> %s",
                         datetime.fromtimestamp(start_ms / 1000, tz=CN_TZ),
                         datetime.fromtimestamp(end_ms / 1000, tz=CN_TZ))
        except (OSError, ValueError, TypeError):
            log.warning("session_override.json 解析失败，忽略")

    # ---- lifecycle ----

    def start(self) -> None:
        errors = self.cfg.validate()
        if errors:
            raise SystemExit("配置错误:\n" + "\n".join(f"  - {e}" for e in errors))
        if not self.cfg.dry_run and not self.cfg.live_confirm:
            raise SystemExit("拒绝实盘：需要 LIVE_CONFIRM=YES（且 DRY_RUN=0）")
        self.dashboard.start()
        log.info(
            "启动 dry_run=%s symbol=%s notional=%s lev=%sx days=%s start=%02d:00 end=%02d:00",
            self.cfg.dry_run,
            self.cfg.symbol,
            self.cfg.grid_notional,
            self.cfg.leverage,
            self.cfg.session_days,
            self.cfg.session_start_hour,
            self.cfg.session_end_hour,
        )

    def stop(self) -> None:
        self.running = False
        self._exit_flatten = True
        self.dashboard.stop()

    # ---- startup ----

    def startup(self) -> None:
        self.symbol_id, sym = self.client.resolve_symbol_id()
        self.symbol_info = sym or {}
        self.tick_size = float(sym.get("tickSize") or 1)
        if self.tick_size <= 0:
            raise SodexApiError(f"无效 tickSize: {self.tick_size}")
        log.info("symbolID=%s tickSize=%s", self.symbol_id, self.tick_size)
        if not self.cfg.dry_run:
            self.client.set_leverage(self.symbol_id, self.cfg.leverage)
        try:
            balance = self.client.available_balance()
            log.info("可用余额: %.2f", balance)
            if not self.cfg.dry_run and balance < self.cfg.grid_notional / self.cfg.leverage * 1.05:
                self.notifier.send("⚠️ 余额不足", f"可用 {balance:.2f} < 所需 {self.cfg.grid_notional / self.cfg.leverage:.2f}")
            req = self.required_margin()
            log.info(
                "保证金预估: %s 网格 %d 层 × 每层 %.2fU + 最大持仓 %.0f 层 = %.0fU（含 %.2fx 缓冲 → %.0fU）",
                self.cfg.grid_side,
                int(req["levels"]),
                req["per_level"],
                req["slots"] - req["levels"],
                req["base"],
                self.cfg.min_margin_factor,
                req["total"],
            )
        except SodexApiError as exc:
            log.warning("查询余额失败: %s", exc)
        self._cleanup_stale()

    def _cleanup_stale(self) -> None:
        if self.cfg.dry_run:
            return
        if self._state_is_recent_active():
            return
        try:
            open_orders = self._fetch_open_orders()
        except SodexApiError as exc:
            log.error("启动清理时挂单查询失败，保留本地状态: %s", exc)
            self.state["loss_of_control"] = True
            self.state["close_pending"] = True
            self.store.save(self.state)
            return
        try:
            pos = self.client.position_info(self.symbol_id)
        except SodexApiError as exc:
            log.error("启动清理时持仓查询失败，保留本地状态: %s", exc)
            self.state["loss_of_control"] = True
            self.state["close_pending"] = True
            self.store.save(self.state)
            return
        needs_cleanup = bool(open_orders) or bool(self.state.get("active")) or bool(
            self.state.get("seeded")
        ) or bool(self.state.get("loss_of_control")) or bool(
            self.state.get("close_pending")
        ) or bool(pos and abs(float(pos.get("quantity") or 0.0)) > 1e-9)
        if not needs_cleanup:
            return
        local_ids = {str(identity) for identity in (self.state.get("active") or {})}
        log.warning(
            "发现历史遗留状态，执行完整关闭事务 orders=%s pos=%s local_ids=%s",
            len(open_orders),
            pos,
            len(local_ids),
        )
        outcome = self._close_live_transaction(
            "启动清理",
            expected_clord_ids=local_ids,
        )
        if outcome["ok"]:
            self.state = default_state()
            self.store.save(self.state)
            return
        self.state["loss_of_control"] = True
        self.state["close_pending"] = True
        self.store.save(self.state)
        self.events.append(
            "grid_loss_of_control",
            reason="startup_cleanup",
            close_confirmed=outcome["close_confirmed"],
            cancels_confirmed=outcome["cancels_confirmed"],
            orders_confirmed_absent=outcome["orders_confirmed_absent"],
        )
        self.notifier.send(
            "⚠️ grid_loss_of_control",
            "启动清理未确认完成 "
            f"close_confirmed={outcome['close_confirmed']} "
            f"cancels_confirmed={outcome['cancels_confirmed']} "
            f"orders_confirmed_absent={outcome['orders_confirmed_absent']}，已保留本地状态",
        )

    def _state_is_recent_active(self) -> bool:
        deployed_at = self.state.get("deployed_at_ms")
        if not self.state.get("seeded") or not deployed_at:
            return False
        start_ms = self.state.get("session_start_ms") or 0
        end_ms = self.state.get("session_end_ms") or 0
        if end_ms > start_ms > 0:
            # explicit persisted window (start-now / long sessions)
            return start_ms <= deployed_at < end_ms and time.time() * 1000 < end_ms
        if (time.time() - deployed_at) / 3600.0 >= 72.0:
            return False
        ref = datetime.fromtimestamp(deployed_at / 1000.0, tz=CN_TZ)
        start, end = self._boundaries(ref)
        return start <= ref < end

    def _boundaries(self, now: datetime) -> tuple[datetime, datetime]:
        """Session boundaries for the active mode (weekly vs legacy sessions)."""
        if self.cfg.grid_mode == "range_weekly":
            return weekly_boundaries(now, self.cfg.weekly_eval_day, self.cfg.weekly_eval_hour)
        return next_session_boundaries(
            now,
            self.cfg.session_days,
            self.cfg.session_start_hour,
            self.cfg.session_end_hour,
            self.cfg.session_span_days,
        )

    # ---- helpers ----

    def _fetch_open_orders(self) -> list[dict[str, Any]]:
        payload = self.client.get_open_orders()
        return [self.client.normalize_order(o) for o in self.client._unwrap_list(payload)]

    def _safe_position(self) -> dict[str, Any] | None:
        try:
            return self.client.position_info(self.symbol_id)
        except SodexApiError as exc:
            log.warning("查询持仓失败: %s", exc)
            return None

    def _cancel_all(
        self,
        orders: list[dict[str, Any]],
        expected_clord_ids: set[str] | None = None,
    ) -> bool:
        captured = list(orders)
        captured_ids = {
            str(order.get("clOrdID") or "") for order in captured
            if order.get("clOrdID")
        }
        target_ids = set(expected_clord_ids or set()) | captured_ids
        for identity in target_ids - captured_ids:
            captured.append({"clOrdID": identity})
        for o in captured:
            try:
                self.client.cancel_order(self.symbol_id, o)
            except SodexApiError as exc:
                log.warning("撤单失败 %s: %s", o.get("orderID") or o.get("clOrdID"), exc)
        stable_absent = 0
        for attempt in range(6):
            try:
                active_ids = {
                    str(order.get("clOrdID") or "")
                    for order in self._fetch_open_orders()
                    if order.get("clOrdID")
                }
            except SodexApiError:
                stable_absent = 0
            else:
                confirmed_absent = (
                    target_ids.isdisjoint(active_ids) if target_ids else not active_ids
                )
                if confirmed_absent:
                    stable_absent += 1
                    if stable_absent >= 3:
                        return True
                else:
                    stable_absent = 0
            if attempt < 5:
                time.sleep(0.25)
        return False

    def _close_live_transaction(
        self,
        reason: str,
        *,
        expected_clord_ids: set[str] | None = None,
        max_passes: int = 3,
    ) -> dict[str, bool]:
        """Fail-closed live cleanup: cancel -> re-read position -> flatten -> verify.

        A cancel can race an order fill, so no pre-cancel position snapshot is ever
        used to decide whether closing is complete.  The transaction succeeds only
        after an empty order book and a stable-zero position have both been observed.
        """
        outcome = {
            "ok": False,
            "cancels_confirmed": False,
            "close_confirmed": False,
            "orders_confirmed_absent": False,
        }
        expected = set(expected_clord_ids or set())
        for _pass in range(max_passes):
            try:
                orders = self._fetch_open_orders()
            except SodexApiError as exc:
                log.error("%s：无法确认当前挂单: %s", reason, exc)
                return outcome

            if orders or expected:
                if not self._cancel_all(orders, expected_clord_ids=expected):
                    log.error("%s：撤单未能稳定确认", reason)
                    return outcome
            outcome["cancels_confirmed"] = True
            expected.clear()

            # Critical R01 boundary: read position only after cancellation is confirmed.
            try:
                pos = self.client.position_info(self.symbol_id)
            except SodexApiError as exc:
                log.error("%s：撤单后无法确认持仓: %s", reason, exc)
                return outcome
            qty_signed = float(pos.get("quantity") or 0.0) if pos else 0.0
            close_side = SIDE_BUY if qty_signed < 0 else SIDE_SELL
            outcome["close_confirmed"] = riskmod.emergency_flatten(
                self.client,
                self.symbol_id,
                abs(qty_signed),
                reason,
                self.notifier.send,
                side=close_side,
            )
            if not outcome["close_confirmed"]:
                return outcome

            # A new/previously unknown order must not be allowed to survive the close.
            try:
                remaining = self._fetch_open_orders()
            except SodexApiError as exc:
                log.error("%s：平仓后无法确认挂单为空: %s", reason, exc)
                return outcome
            if remaining:
                outcome["cancels_confirmed"] = False
                outcome["orders_confirmed_absent"] = False
                continue
            outcome["orders_confirmed_absent"] = True

            # Reconfirm stable flat *after* the final empty-book observation so a fill
            # that happened while cancellation settled cannot be hidden by an old read.
            try:
                final_pos = self.client.position_info(self.symbol_id)
            except SodexApiError as exc:
                log.error("%s：最终持仓确认失败: %s", reason, exc)
                return outcome
            final_signed = float(final_pos.get("quantity") or 0.0) if final_pos else 0.0
            final_side = SIDE_BUY if final_signed < 0 else SIDE_SELL
            outcome["close_confirmed"] = riskmod.emergency_flatten(
                self.client,
                self.symbol_id,
                abs(final_signed),
                f"{reason}最终确认",
                self.notifier.send,
                side=final_side,
            )
            if not outcome["close_confirmed"]:
                return outcome

            try:
                last_orders = self._fetch_open_orders()
            except SodexApiError as exc:
                log.error("%s：最终挂单确认失败: %s", reason, exc)
                outcome["orders_confirmed_absent"] = False
                return outcome
            if last_orders:
                outcome["cancels_confirmed"] = False
                outcome["orders_confirmed_absent"] = False
                continue

            outcome["ok"] = True
            outcome["cancels_confirmed"] = True
            outcome["orders_confirmed_absent"] = True
            return outcome

        log.error("%s：关闭事务在 %d 轮内未稳定收敛", reason, max_passes)
        return outcome

    def _build_built_grid(self) -> gridmod.BuiltGrid:
        if self.cfg.grid_mode == "absolute":
            return gridmod.build_absolute_grid(
                self.state["lower"],
                self.state["upper"],
                self.cfg.grid_levels,
                tick=getattr(self, "tick_size", 1.0),
            )
        return gridmod.build_grid(
            self.state["anchor_mid"],
            self.cfg.range_pct,
            self.cfg.grid_levels,
            tick=getattr(self, "tick_size", 1.0),
        )

    def _place_intents(self, intents: list[gridmod.Intent]) -> list[dict[str, Any]]:
        """Execute intents. Cancels run unconditionally; every place is
        verified against the exchange response (rejected/downsized orders are
        reported so the caller can retry). Returns place outcomes:
        [{clOrdID, ok, intent}]."""
        outcomes: list[dict[str, Any]] = []
        for it in intents:
            if it.kind == "cancel":
                self.client.cancel_order(self.symbol_id, {"orderID": it.order_id})
            elif it.kind == "place" and it.order:
                order = it.order
                try:
                    res = self.client.place_limit_order(
                        symbol_id=self.symbol_id,
                        side=order["side"],
                        price=order["price"],
                        quantity=order["size"],
                        reduce_only=order["reduce_only"],
                    )
                    cl = res.get("clOrdID")
                    parsed = (res.get("orders") or [{}])[0] if isinstance(res.get("orders"), list) else {}
                    status = str(parsed.get("status") or "")
                    qty = parsed.get("quantity")
                    qty_ok = qty is None or abs(float(qty) - float(order["size"])) < 1e-9
                    ok = bool(cl) and qty_ok and (
                        not status or status.upper() in ("NEW", "ACCEPTED", "OPEN", "PLACED", "OK")
                    )
                    outcomes.append({"clOrdID": cl, "ok": ok, "intent": it})
                    if not ok:
                        log.warning(
                            "下单疑似被拒/缩量: price=%s qty=%s status=%s resp=%s",
                            order["price"],
                            order["size"],
                            status,
                            parsed,
                        )
                        self.events.append(
                            "order_reject", price=order["price"], qty=order["size"], status=status
                        )
                except SodexApiError as exc:
                    log.warning("下单失败 price=%s: %s", order["price"], exc)
                    outcomes.append({"clOrdID": None, "ok": False, "intent": it})
        return outcomes

    # ---- margin guard & retry queue ----

    def _margin_reserve(self) -> float:
        """Reserve headroom using the current session's real layer notional when available."""
        reserve_levels = max(0.0, float(self.cfg.margin_reserve_levels))
        leverage = max(1.0, float(self.cfg.leverage))
        state = getattr(self, "state", None)
        if isinstance(state, dict):
            try:
                size_base = float(state.get("size_base") or 0.0)
                prices = [float(value) for value in (state.get("levels") or [])]
            except (TypeError, ValueError):
                size_base = 0.0
                prices = []
            valid_prices = [price for price in prices if math.isfinite(price) and price > 0.0]
            if math.isfinite(size_base) and size_base > 0.0 and valid_prices:
                per_level = max(valid_prices) * size_base / leverage
                return per_level * reserve_levels
        per_level = float(self.cfg.grid_notional) / leverage / max(1.0, float(self.cfg.grid_levels))
        return per_level * reserve_levels

    def required_margin(
        self,
        levels: list[int] | None = None,
        anchor: float | None = None,
    ) -> dict[str, float]:
        """保守估算完整网格所需的保证金（启动门槛用）。

        极端状态下"挂单 + 持仓"会同时占用保证金：
        - 网格所有层都有挂单（最多 grid_levels 层）；
        - 中性模式下价格冲到一侧极限时，该侧全部层已成交为持仓
          （最多 max(上方层, 下方层) 层），同时下方替换单仍挂着。
        """
        n_levels = float(len(levels)) if levels else float(max(3, self.cfg.grid_levels))
        per_level = self.cfg.grid_notional / max(1, self.cfg.leverage) / max(1.0, n_levels)
        if self.cfg.grid_side == "neutral" and levels and anchor:
            above = sum(1 for lvl in levels if lvl > anchor)
            below = sum(1 for lvl in levels if lvl < anchor)
            pos_slots = float(max(above, below))
        elif self.cfg.grid_side == "neutral":
            pos_slots = float(math.ceil(n_levels / 2))
        else:
            pos_slots = 0.0
        slots = n_levels + pos_slots
        base = slots * per_level
        total = base * self.cfg.min_margin_factor
        return {
            "levels": n_levels,
            "per_level": per_level,
            "slots": slots,
            "base": base,
            "total": total,
        }

    def max_affordable_notional(self, balance: float) -> float:
        """给定余额下能安全运行的整数 GRID_NOTIONAL 建议值。"""
        req = self.required_margin()
        if balance <= 0 or req["total"] <= 0:
            return 0.0
        factor = req["total"] / req["base"] if req["base"] else 1.0
        notional = balance * self.cfg.leverage / (req["slots"] / max(1, req["levels"])) / factor
        return max(0.0, float(int(notional // 10) * 10))

    def _batch_margin(self, intents: list[gridmod.Intent]) -> float:
        return sum(
            it.order["price"] * it.order["size"] / max(1, self.cfg.leverage)
            for it in intents
            if it.kind == "place" and it.order and not it.order.get("reduce_only")
        )

    def _margin_blocked(self, required: float, available: float) -> None:
        now = time.time()
        if now - self._last_margin_alert >= 600:
            self._last_margin_alert = now
            reserve = self._margin_reserve()
            self.notifier.send(
                "⚠️ 保证金不足，暂停挂单",
                f"本批需 {required:.1f}U，可用 {available:.1f}U（需预留 {reserve:.1f}U）。"
                "充值或调低 GRID_NOTIONAL 后会自动恢复。",
            )
            self.events.append(
                "margin_blocked", required=round(required, 2), available=round(available, 2)
            )
            log.warning(
                "保证金不足，跳过挂单: 需 %.1fU 可用 %.1fU 预留 %.1fU",
                required,
                available,
                self._margin_reserve(),
            )

    @staticmethod
    def _retry_key(entry: dict[str, Any]) -> str:
        return f"{entry['side']}:{entry['level_index']}"

    def _upsert_retry(self, retry: list[dict[str, Any]], order: dict[str, Any], attempts: int = 0) -> None:
        key = f"{order['side']}:{order['level_index']}"
        now_ms = int(time.time() * 1000)
        for entry in retry:
            if self._retry_key(entry) == key:
                if attempts:
                    entry["attempts"] = entry.get("attempts", 0) + attempts
                    entry["last_attempt_ms"] = now_ms
                return
        retry.append(
            {
                "level_index": order["level_index"],
                "side": order["side"],
                "price": order["price"],
                "size": order["size"],
                "reduce_only": order.get("reduce_only", False),
                "attempts": attempts,
                "last_attempt_ms": now_ms if attempts else 0,
            }
        )

    def _drop_retry(self, retry: list[dict[str, Any]], level_index: int, side: int) -> None:
        retry[:] = [
            e for e in retry if not (e["level_index"] == level_index and e["side"] == side)
        ]

    def _pending_retry_intents(
        self, retry: list[dict[str, Any]], now_ms: int, max_writes: int
    ) -> list[gridmod.Intent]:
        """Retry-queue entries -> place intents, respecting min retry gap."""
        intents: list[gridmod.Intent] = []
        for entry in retry:
            if len(intents) >= max_writes:
                break
            last = entry.get("last_attempt_ms", 0)
            if last and now_ms - last < self.cfg.retry_gap_ms:
                continue
            intents.append(
                gridmod.Intent(
                    kind="place",
                    order={
                        "level_index": entry["level_index"],
                        "side": entry["side"],
                        "price": entry["price"],
                        "size": entry["size"],
                        "reduce_only": entry.get("reduce_only", False),
                    },
                )
            )
        return intents

    def _classify_suspects(
        self,
        prev_active: dict[str, dict[str, Any]],
        disappeared: list[str],
        traded: set[str],
        suspect: dict[str, dict[str, Any]],
        pos_qty: float,
        prev_pos: float | None = None,
    ) -> tuple[set[str], set[str]]:
        """对"消失但成交明细未见"的挂单做延迟确认，防止误判丢单重复挂单。

        - 成交明细已可见，或仓位变化符合该单成交效果 -> 确认成交（补对侧单）
        - 连续 lost_confirm_ticks 个 tick 无成交 -> 确认丢单（进重试队列）
        - 其余 -> 继续挂起等待下一 tick

        Returns (fills_extra, lost_keys)。
        """
        fills_extra: set[str] = set()
        lost_keys: set[str] = set()
        for key in list(disappeared):
            if key in traded or str(key).startswith("fill-"):
                suspect.pop(key, None)
                continue
            prev = prev_active[key]
            size = float(prev["size"])
            expected = size if prev["side"] == SIDE_BUY else -size
            info = suspect.get(key)
            if info is None:
                suspect[key] = {
                    "level_index": prev["level_index"],
                    "side": prev["side"],
                    "price": prev["price"],
                    "size": size,
                    "ticks": 1,
                    "pos_at_disappear": prev_pos if prev_pos is not None else pos_qty,
                }
                continue
            delta = pos_qty - float(info["pos_at_disappear"])
            if abs(delta - expected) <= 0.5 * size:
                fills_extra.add(key)
                suspect.pop(key, None)
                continue
            info["ticks"] += 1
            if info["ticks"] >= self.cfg.lost_confirm_ticks:
                lost_keys.add(key)
                suspect.pop(key, None)
        return fills_extra, lost_keys

    @staticmethod
    def _split_crossed(
        intents: list[gridmod.Intent], bid: float | None, ask: float | None
    ) -> tuple[list[gridmod.Intent], list[gridmod.Intent]]:
        kept: list[gridmod.Intent] = []
        crossed: list[gridmod.Intent] = []
        for it in intents:
            if it.kind != "place" or not it.order:
                kept.append(it)
                continue
            price = it.order["price"]
            if it.order["side"] == SIDE_BUY and ask is not None and price >= ask:
                crossed.append(it)
            elif it.order["side"] == SIDE_SELL and bid is not None and price <= bid:
                crossed.append(it)
            else:
                kept.append(it)
        return kept, crossed

    # ---- session actions ----

    def _weekly_decision(self, price: float) -> str:
        now_ms = int(time.time() * 1000)
        if riskmod.in_stop_cooldown(now_ms, self.state.get("cooldown_until_ms") or 0):
            return "skip_cooldown"
        stop_close = self.state.get("stop_week_close")
        if stop_close and not riskmod.distance_recovered(price, stop_close, self.cfg.stop_dist_recover):
            return "skip_distance"
        try:
            klines_1h = self.client.fetch_closed_klines("1h", limit=240)
        except SodexApiError as exc:
            log.warning("获取 1h K线失败，本周保守空仓: %s", exc)
            return "skip_detector"
        sig = riskmod.compute_d4_signal(
            klines_1h,
            self.cfg.detector_rng72_lo,
            self.cfg.detector_rng72_hi,
            self.cfg.detector_pw_er_thr,
        )
        if sig is None:
            return "skip_detector"
        self.state["weekly_rng72"] = round(sig["rng72"], 4)
        self.state["weekly_er24"] = round(sig["pw_er"], 4)
        return "deploy" if sig["deploy"] else "skip_detector"

    def deploy(self) -> None:
        if not self.cfg.dry_run and (
            self.state.get("loss_of_control") or self.state.get("close_pending")
        ):
            log.error("拒绝部署：上次关闭事务仍未确认完成")
            self.events.append("deploy_blocked", reason="unresolved_close")
            self.notifier.send(
                "⚠️ 拒绝部署",
                "检测到 loss_of_control/close_pending，必须先完成并确认账户清理",
            )
            self.phase = "flattening"
            return
        if self.cfg.grid_mode == "range_weekly":
            klines = self.client.fetch_closed_klines("15m", limit=8)
            anchor = None
            try:
                ticker = self.client.get_ticker()
                anchor = ticker.get("mid") or ticker.get("last")
            except SodexApiError as exc:
                log.warning("获取实时 ticker 失败，回退到已收盘K线: %s", exc)
            if not anchor and klines:
                anchor = klines[-1]["close"]
            if not anchor:
                raise SodexApiError("无法获取锚定价格")
            decision = self._weekly_decision(anchor)
            self.state["weekly_decision"] = decision
            self.state["weekly_week_start"] = (
                self.session_start.strftime("%Y-%m-%d") if self.session_start else ""
            )
            self.store.save(self.state)
            if decision != "deploy":
                msg = {
                    "skip_detector": "本周检测器未通过（rng72/上周ER 不满足区间条件），空仓",
                    "skip_cooldown": "上周触发止损，本周冷却空仓",
                    "skip_distance": "价格距止损位不足 5%，继续等待",
                }.get(decision, "本周空仓")
                log.warning("%s rng72=%s pw_er=%s", msg,
                            self.state.get("weekly_rng72"), self.state.get("weekly_er24"))
                self.events.append("skip", reason=decision, msg=msg)
                self.notifier.send("⏭️ 本周空仓", msg)
                self.phase = "skipped"
                return
            width = min(
                max(self.state["weekly_rng72"] or self.cfg.range_width_min, self.cfg.range_width_min),
                self.cfg.range_width_max,
            )
            built = gridmod.build_range_weekly_grid(
                anchor, width, self.cfg.grid_levels, tick=getattr(self, "tick_size", 1.0)
            )
            self.events.append(
                "deploy",
                rng72=round(self.state["weekly_rng72"], 4),
                pw_er=round(self.state["weekly_er24"], 4),
                levels=self.cfg.grid_levels,
                width=round(width * 100, 2),
                anchor=round(anchor, 2),
            )
            self.notifier.send(
                "✅ 本周检测通过",
                f"rng72={self.state['weekly_rng72']*100:.1f}% 上周ER="
                f"{self.state['weekly_er24']:.3f} 宽度={width*100:.1f}% "
                f"层数={self.cfg.grid_levels} 锚点={anchor:.0f}（挂单在保证金校验后）",
            )
        else:
            klines = self.client.fetch_closed_klines("15m", limit=700)
            if len(klines) < 2:
                raise SodexApiError("K线数据不足")
            prior = riskmod.prior_week_return(klines)
            if prior is not None and riskmod.should_skip(prior, self.cfg.skip_weekly_gain_pct):
                self.state["session_key"] = session_key(self.session_start)  # type: ignore[arg-type]
                self.state["skipped"] = True
                self.store.save(self.state)
                msg = f"上周涨幅 {prior:.2f}% > {self.cfg.skip_weekly_gain_pct}%，本周跳过"
                log.warning(msg)
                self.events.append("skip", prior_pct=round(prior, 2), threshold=self.cfg.skip_weekly_gain_pct)
                self.notifier.send("⏭️ 跳过本周", msg)
                self.phase = "skipped"
                return
            anchor = None
            try:
                ticker = self.client.get_ticker()
                anchor = ticker.get("mid") or ticker.get("last")
            except SodexApiError as exc:
                log.warning("获取实时 ticker 失败，回退到已收盘K线: %s", exc)
            if not anchor:
                anchor = klines[-1]["close"]
            if self.cfg.grid_mode == "absolute":
                built = gridmod.build_absolute_grid(
                    self.cfg.grid_lower,
                    self.cfg.grid_upper,
                    self.cfg.grid_levels,
                    tick=getattr(self, "tick_size", 1.0),
                )
            else:
                built = gridmod.build_grid(
                    anchor,
                    self.cfg.range_pct,
                    self.cfg.grid_levels,
                    tick=getattr(self, "tick_size", 1.0),
                )
        size_base = self.cfg.grid_notional / self.cfg.grid_levels / anchor
        min_notional = float(self.symbol_info.get("minNotional") or 0) if self.symbol_info else 0.0
        per_level_notional = size_base * anchor
        if min_notional > 0 and per_level_notional < min_notional:
            now_ms = int(time.time() * 1000)
            max_levels = max(1, int(self.cfg.grid_notional / min_notional))
            if now_ms - self.state.get("deploy_alert_ms", 0) > 600_000:
                self.state["deploy_alert_ms"] = now_ms
                self.store.save(self.state)
                self.notifier.send(
                    "⚠️ 单笔名义不足，未部署",
                    f"{self.cfg.grid_levels} 层 × {self.cfg.grid_notional:.0f}U → 每层 {per_level_notional:.2f}U"
                    f" < 交易所下限 {min_notional:.0f}U。请将 GRID_LEVELS 降到 ≤ {max_levels}，或提高 GRID_NOTIONAL。",
                )
            log.warning(
                "单笔名义不足，跳过部署: 每层 %.2fU < 下限 %.0fU（最多 %d 层）",
                per_level_notional,
                min_notional,
                max_levels,
            )
            return
        seeds = gridmod.seed_orders(built, anchor, mode=self.cfg.grid_side, skip_band=self.cfg.skip_band)
        n_buys = sum(1 for s in seeds if s.side == SIDE_BUY)
        n_sells = len(seeds) - n_buys
        log.info(
            "部署网格 anchor=%.2f [%d, %d] 层数=%d spacing=%.2f size=%s 买单=%d 卖单=%d side=%s",
            anchor,
            built.lower,
            built.upper,
            len(built.levels),
            built.spacing,
            f"{size_base:.5f}",
            n_buys,
            n_sells,
            self.cfg.grid_side,
        )
        self.state.update(
            {
                "session_key": session_key(self.session_start),  # type: ignore[arg-type]
                "anchor_mid": anchor,
                "lower": built.lower,
                "upper": built.upper,
                "levels": built.levels,
                "size_base": size_base,
                "seeded": False,
                "active": {},
                "frozen_orders": {},
                "fill_missing": None,
                "skipped": False,
                "stopped": False,
                "deployed_at_ms": int(time.time() * 1000),
                "session_start_ms": int(self.session_start.timestamp() * 1000)
                if self.session_start else int(time.time() * 1000),
                "session_end_ms": int(self.session_end.timestamp() * 1000)
                if self.session_end else 0,
                "session_start_pnl_base": self._safe_balance(),
            }
        )
        if self.cfg.dry_run:
            for s in seeds:
                log.info(
                    "  [DRY] 挂单 side=%s level=%d price=%d qty=%s reduceOnly=%s",
                    "buy" if s.side == SIDE_BUY else "sell",
                    s.level_index,
                    s.price,
                    f"{size_base:.5f}",
                    s.reduce_only,
                )
            if self.cfg.fill_missing and self.cfg.grid_mode == "absolute":
                mid = (self.state["lower"] + self.state["upper"]) / 2
                missing = gridmod.missing_level_indices(
                    built.levels, anchor, mid, self.cfg.skip_band, built.spacing
                )
                if missing:
                    log.info(
                        "  [DRY] 补层单: %d 层 触发价=%d 总量=%s 层=%s",
                        len(missing),
                        max(int(round(anchor - self.cfg.fill_offset)), 1),
                        f"{len(missing)*size_base:.5f}",
                        missing,
                    )
            self.state["seeded"] = True
            self.store.save(self.state)
            self.phase = "active"
            return
        available = self.client.available_margin()
        req = self.required_margin(built.levels, anchor)
        if available is None:
            now_ms = int(time.time() * 1000)
            if now_ms - self.state.get("deploy_alert_ms", 0) > 600_000:
                self.state["deploy_alert_ms"] = now_ms
                self.store.save(self.state)
                self.notifier.send(
                    "⚠️ 保证金状态未知，未部署",
                    "无法可靠读取可用保证金；为避免盲部署，本轮不发送任何订单。",
                )
            log.warning("可用保证金无法确认，跳过部署")
            return
        if available < req["total"]:
            now_ms = int(time.time() * 1000)
            if now_ms - self.state.get("deploy_alert_ms", 0) > 600_000:
                self.state["deploy_alert_ms"] = now_ms
                self.store.save(self.state)
                suggest = self.max_affordable_notional(available)
                self.notifier.send(
                    "⚠️ 保证金不足，未部署",
                    f"{self.cfg.grid_side} 网格 {int(req['levels'])} 层 × 每层 {req['per_level']:.2f}U"
                    f" + 最大持仓 {req['slots'] - req['levels']:.0f} 层 = {req['base']:.0f}U"
                    f"（含 {self.cfg.min_margin_factor:.2f}x 缓冲 → 需 {req['total']:.0f}U）。"
                    f"当前可用 {available:.1f}U。请充值，或将 GRID_NOTIONAL 调低到 ≤ {suggest:.0f}（建议 {suggest:.0f}）。",
                )
            log.warning(
                "保证金不足，跳过部署: 需 %.1fU（%d层×%.2f + 持仓%.0f层） 可用 %.1fU",
                req["total"],
                int(req["levels"]),
                req["per_level"],
                req["slots"] - req["levels"],
                available,
            )
            return
        orders = [
            {
                "clOrdID": f"wkg-{int(time.time()*1000)}-{uuid4().hex[:8]}",
                "modifier": 1,
                "side": s.side,
                "type": 1,
                "timeInForce": 1,
                "price": str(s.price),
                "quantity": str(size_base),
                "reduceOnly": s.reduce_only,
                "positionSide": 1,
            }
            for s in seeds
        ]
        placed_orders: list[dict[str, Any]] = []
        batch_size = 5
        for i in range(0, len(orders), batch_size):
            chunk = orders[i:i + batch_size]
            try:
                self.client.place_orders(self.symbol_id, chunk)
            except AmbiguousWriteError as exc:
                # A signed write may already have reached SODEX. Never resend an
                # unresolved batch: reconcile/clean it up by identity instead.
                attempted = placed_orders + chunk
                attempted_ids = {
                    str(order.get("clOrdID") or "")
                    for order in attempted
                    if order.get("clOrdID")
                }
                log.error("部署写入结果不明，禁止重发并进入清理: %s", exc)
                cleanup = self._close_live_transaction(
                    "部署写入结果不明",
                    expected_clord_ids=attempted_ids,
                )
                self.state["seeded"] = False
                if cleanup["ok"]:
                    self.state["active"] = {}
                    self.phase = "idle"
                else:
                    attempted_set = set(attempted_ids)
                    self.state["active"] = {
                        o["clOrdID"]: {
                            "level_index": s.level_index,
                            "side": s.side,
                            "price": s.price,
                            "size": size_base,
                        }
                        for s, o in zip(seeds, orders)
                        if o["clOrdID"] in attempted_set
                    }
                    self.state["loss_of_control"] = True
                    self.phase = "stopped"
                self.store.save(self.state)
                self.events.append(
                    "deploy_ambiguous_write",
                    cleanup_ok=bool(cleanup["ok"]),
                    attempted=len(attempted_ids),
                )
                self.notifier.send(
                    "⚠️ 部署写入结果不明",
                    f"禁止自动重发；清理确认={cleanup['ok']}，请检查交易所订单与持仓。",
                )
                return
            except SodexApiError as exc:
                log.warning("部署第 %d 批下单失败: %s", i // batch_size + 1, exc)
                break
            placed_orders.extend(chunk)
            if i + batch_size < len(orders):
                time.sleep(5)
        placed_ids = {
            str(order.get("clOrdID") or "")
            for order in placed_orders
            if order.get("clOrdID")
        }
        result = {"count": len(placed_orders)}
        active = {}
        for s, o in zip(seeds, orders):
            if o["clOrdID"] in placed_ids:
                active[o["clOrdID"]] = {
                    "level_index": s.level_index,
                    "side": s.side,
                    "price": s.price,
                    "size": size_base,
                }
        self.state["active"] = active
        self.state["seeded"] = len(placed_orders) == len(orders)
        if not self.state["seeded"]:
            log.warning(
                "部署仅确认 %d/%d 张订单；仅登记已确认批次，缺失层交由 active tick 补齐",
                len(placed_orders),
                len(orders),
            )
            self.events.append(
                "deploy_partial",
                acknowledged=len(placed_orders),
                intended=len(orders),
            )
        if self.state["seeded"] and self.cfg.fill_missing and self.cfg.grid_mode == "absolute":
            mid = (self.state["lower"] + self.state["upper"]) / 2
            missing = gridmod.missing_level_indices(
                built.levels, anchor, mid, self.cfg.skip_band, built.spacing
            )
            if missing:
                combined_price = max(int(round(anchor - self.cfg.fill_offset)), 1)
                fill_qty = len(missing) * size_base
                fill_cl = f"wkg-fill-{int(time.time()*1000)}-{uuid4().hex[:8]}"
                fill_orders = [
                    {
                        "clOrdID": fill_cl,
                        "modifier": 1,
                        "side": SIDE_BUY,
                        "type": 1,
                        "timeInForce": 1,
                        "price": str(combined_price),
                        "quantity": str(fill_qty),
                        "reduceOnly": False,
                        "positionSide": 1,
                    }
                ]
                result_fill = self.client.place_orders(self.symbol_id, fill_orders)
                self.state["fill_missing"] = {
                    "clOrdID": fill_cl,
                    "levels": missing,
                    "price": combined_price,
                    "size": size_base,
                }
                log.info(
                    "补层单已挂: 缺失 %d 层 触发价=%d 总量=%s 结果=%s 层=%s",
                    len(missing),
                    combined_price,
                    f"{fill_qty:.5f}",
                    result_fill,
                    missing,
                )
        else:
            self.state["fill_missing"] = None
        self.store.save(self.state)
        self.phase = "active"
        self.events.append(
            "deploy",
            anchor=round(anchor, 2),
            lower=built.lower,
            upper=built.upper,
            buys=n_buys,
            sells=n_sells,
            dry_run=self.cfg.dry_run,
        )
        self.notifier.deploy(
            f"anchor={anchor:.0f} 区间[{built.lower},{built.upper}] "
            f"买单{n_buys}张 卖单{n_sells}张 size={size_base:.5f} 结果={result.get('count')}"
        )

    def _safe_balance(self) -> float | None:
        try:
            return self.client.available_balance()
        except SodexApiError:
            return None

    def tick_active(self) -> None:
        klines = self.client.fetch_closed_klines("15m", limit=8)
        if not klines:
            raise SodexApiError("15m closed-kline response is empty; refusing a false-healthy tick")
        close = klines[-1]["close"]
        stop = riskmod.check_stop(close, self.state["lower"], self.state["upper"], self.cfg.stop_buffer)
        if self.cfg.dry_run:
            if stop:
                self.state["stopped"] = True
                self.state["stop_reason"] = f"{stop} close={close:.2f}"
                if self.cfg.grid_mode == "range_weekly":
                    self.state["stop_week_close"] = close
                    cooldown_until = next_monday_after(
                        datetime.now(CN_TZ),
                        self.cfg.weekly_eval_day,
                        self.cfg.weekly_eval_hour,
                    ) + timedelta(days=7 * self.cfg.stop_cooldown_weeks)
                    self.state["cooldown_until_ms"] = int(cooldown_until.timestamp() * 1000)
                self.store.save(self.state)
                self.phase = "stopped"
                self.events.append(
                    "stop",
                    reason=self.state["stop_reason"],
                    qty=0.0,
                    ok=True,
                    dry_run=True,
                )
                log.info("[DRY] 止损触发 %s close=%.2f；未发送撤单或平仓写请求", stop, close)
                return
            self._funding_estimate(close)
            return
        if stop:
            try:
                pos = self.client.position_info(self.symbol_id)
                position_known = True
            except SodexApiError as exc:
                log.error("止损时持仓查询失败，禁止宣告平仓完成: %s", exc)
                pos = None
                position_known = False
            qty = abs(pos["quantity"]) if pos else 0.0
            close_side = SIDE_BUY if (pos and pos["quantity"] < 0) else SIDE_SELL
            ok = position_known and riskmod.emergency_flatten(
                self.client, self.symbol_id, qty, f"止损触发({stop}) close={close:.2f}",
                self.notifier.send, side=close_side,
            )
            local_ids = {
                str(identity) for identity in (self.state.get("active") or {})
            }
            try:
                stop_orders = self._fetch_open_orders()
            except SodexApiError:
                stop_orders = []
            cancelled = self._cancel_all(
                stop_orders, expected_clord_ids=local_ids
            )
            self.state["stopped"] = True
            self.state["stop_reason"] = f"{stop} close={close:.2f}"
            if ok and cancelled:
                self.state["frozen_orders"] = {}
            else:
                self.state["loss_of_control"] = True
                self.events.append(
                    "grid_loss_of_control", close_confirmed=ok,
                    cancels_confirmed=cancelled,
                )
                self.notifier.send(
                    "⚠️ grid_loss_of_control",
                    f"close_confirmed={ok} cancels_confirmed={cancelled}，禁止重新开仓并保留订单状态",
                )
            if self.cfg.grid_mode == "range_weekly":
                self.state["stop_week_close"] = close
                cooldown_until = next_monday_after(
                    datetime.now(CN_TZ), self.cfg.weekly_eval_day, self.cfg.weekly_eval_hour
                ) + timedelta(
                    days=7 * self.cfg.stop_cooldown_weeks
                )
                self.state["cooldown_until_ms"] = int(cooldown_until.timestamp() * 1000)
            self.store.save(self.state)
            self.phase = "stopped"
            self.events.append("stop", reason=self.state["stop_reason"], qty=round(qty, 6), ok=ok)
            self.notifier.stop(f"close={close:.2f} 触发{stop}线，已平仓 ok={ok}")
            return

        open_orders = self._fetch_open_orders()
        if not open_orders and self.state["active"]:
            log.warning(
                "交易所挂单为空但本地有 %d 张活动单，跳过本 tick 对账（防止误判全部成交）",
                len(self.state["active"]),
            )
            self._funding_estimate(close)
            return
        pos = self._safe_position()
        pos_qty = abs(pos["quantity"]) if pos else 0.0
        fm_old = self.state.get("fill_missing")
        open_orders, extra_active, fm_next = gridmod.resolve_fill_missing(
            fm_old, open_orders, pos_qty
        )
        if fm_next != fm_old:
            self.state["fill_missing"] = fm_next
            if fm_next is None and fm_old:
                if extra_active:
                    log.info("补层单已成交，标记 %d 层为已持有，等待补卖单", len(extra_active))
                else:
                    log.warning("补层单消失但仓位不足，按未成交处理（可能被撤单）")
        prev_active = dict(self.state["active"])
        prev_active.update(extra_active)
        suspect = self.state.setdefault("suspect", {})
        for key in list(suspect):
            if key in prev_active:
                continue
            info = suspect[key]
            prev_active[key] = {
                "level_index": info["level_index"],
                "side": info["side"],
                "price": info["price"],
                "size": info["size"],
            }
        for key in list(suspect):
            info = suspect[key]
            if any(
                a.get("price") == info["price"] and a.get("side") == info["side"]
                for a in open_orders
            ):
                suspect.pop(key, None)
        built = self._build_built_grid()
        exchange_keys = {
            str(o.get("clOrdID") or o.get("orderID"))
            for o in open_orders
            if o.get("clOrdID") or o.get("orderID")
        }
        disappeared = [
            k for k in prev_active
            if k not in exchange_keys and not str(k).startswith("fill-")
        ]
        traded: set[str] | None = set()
        if disappeared:
            traded = self.client.recent_trade_clord_ids() or set()
        pos_signed = pos["quantity"] if pos else 0.0
        fills_extra, lost_keys = self._classify_suspects(
            prev_active, disappeared, traded, suspect, pos_signed,
            prev_pos=self._last_pos_qty,
        )
        traded = (traded or set()) | fills_extra
        plan = gridmod.plan(
            open_orders=open_orders,
            prev_active=prev_active,
            grid=built,
            mid=close,
            anchor=self.state["anchor_mid"],
            size_base=self.state["size_base"],
            mode=self.cfg.grid_side,
            skip_band=self.cfg.skip_band,
            seeded=self.state["seeded"],
            max_writes=10,
            traded=traded,
            lost_keys=lost_keys,
            position_qty=pos_signed,
        )
        if plan["fills"]:
            log.info(
                "检测到成交 %d 笔: %s",
                len(plan["fills"]),
                [
                    {"side": "buy" if f["side"] == SIDE_BUY else "sell", "price": f["price"]}
                    for f in plan["fills"]
                ],
            )
            self.events.append(
                "fills",
                count=len(plan["fills"]),
                detail=[
                    {"side": "buy" if f["side"] == SIDE_BUY else "sell", "price": f["price"]}
                    for f in plan["fills"]
                ],
            )
            for f in plan["fills"]:
                self.state["fees_estimate"] += (
                    f["price"] * self.state["size_base"] * self.cfg.maker_fee
                )
        retry = self.state.setdefault("retry_queue", [])
        if plan["lost"]:
            for lo in plan["lost"]:
                self._upsert_retry(retry, lo)
            log.warning(
                "检测到 %d 张挂单未上交易所（被拒/被撤），进入重试队列: %s",
                len(plan["lost"]),
                [x["price"] for x in plan["lost"]],
            )
            self.events.append(
                "orders",
                count=len(plan["lost"]),
                detail=[{"kind": "retry", "price": x["price"]} for x in plan["lost"]],
            )
        now_ms = int(time.time() * 1000)
        intents = list(plan["intents"])
        intents += self._pending_retry_intents(retry, now_ms, max(0, 10 - len(intents)))
        cancel_intents = [i for i in intents if i.kind == "cancel"]
        place_intents = [i for i in intents if i.kind == "place"]
        plan_place_keys = {
            (i.order["side"], i.order["level_index"])
            for i in plan["intents"]
            if i.kind == "place" and i.order
        }
        size_base_now = self.state.get("size_base", 0.0)
        if size_base_now > 0:
            frozen_store = self.state.setdefault("frozen_orders", {})
            kept_place, extra_cancels, frozen_new, plan_next, locked_state = gridmod.lockdown_filter(
                place_intents,
                open_orders,
                plan["next_active"],
                pos_signed,
                self.cfg.lock_levels,
                size_base_now,
            )
            if locked_state[0] or locked_state[1]:
                place_intents = kept_place
                for oid in extra_cancels:
                    cancel_intents.append(gridmod.Intent(kind="cancel", order_id=oid))
                plan["next_active"] = plan_next
                if frozen_new:
                    frozen_store.update(frozen_new)
                    self.events.append(
                        "lockdown",
                        side="long" if locked_state[0] else "short",
                        net=round(pos_signed, 6),
                        levels=self.cfg.lock_levels,
                        frozen=len(frozen_store),
                    )
                    log.warning(
                        "装死冻结：净%s %.4f 达阈值 %d 层，冻结/撤除 %d 张同向挂单（保留止盈）",
                        "多" if locked_state[0] else "空",
                        pos_signed,
                        self.cfg.lock_levels,
                        len(frozen_new),
                    )
            elif frozen_store:
                restored = 0
                existing_levels = {
                    a.get("level_index")
                    for a in plan["next_active"].values()
                } | {
                    i.order["level_index"]
                    for i in plan["intents"]
                    if i.kind == "place" and i.order
                }
                for key in list(frozen_store):
                    info = frozen_store.pop(key)
                    if info["level_index"] in existing_levels:
                        continue
                    place_intents.append(
                        gridmod.Intent(
                            kind="place",
                            order={
                                "level_index": info["level_index"],
                                "side": info["side"],
                                "price": info["price"],
                                "size": info["size"],
                            },
                        )
                    )
                    existing_levels.add(info["level_index"])
                    restored += 1
                self.events.append("lockdown_release", restored=restored)
                log.info("装死解除，恢复挂单 %d 张", restored)
        if place_intents:
            required = self._batch_margin(place_intents)
            available = self.client.available_margin()
            if available is None:
                log.warning("可用保证金无法确认，本 tick 禁止新增挂单")
                now_ts = time.time()
                if now_ts - self._last_margin_alert > 600:
                    self._last_margin_alert = now_ts
                    self.notifier.send(
                        "⚠️ 保证金状态未知",
                        "无法可靠读取可用保证金；本 tick 已禁止新增挂单。",
                    )
                for it in place_intents:
                    if it.order and (it.order["side"], it.order["level_index"]) in plan_place_keys:
                        self._upsert_retry(retry, it.order)
                place_intents = []
            elif required > max(0.0, available - self._margin_reserve()):
                self._margin_blocked(required, available)
                for it in place_intents:
                    if it.order and (it.order["side"], it.order["level_index"]) in plan_place_keys:
                        self._upsert_retry(retry, it.order)
                place_intents = []
        if place_intents:
            try:
                tk = self.client.get_ticker()
            except SodexApiError:
                tk = {}
            bid, ask = tk.get("bid"), tk.get("ask")
            if bid is not None and ask is not None:
                kept, crossed = self._split_crossed(place_intents, bid, ask)
                if crossed:
                    log.warning(
                        "跳过 %d 张将穿越盘口的挂单（等价格回归再试）: %s",
                        len(crossed),
                        [i.order["price"] for i in crossed],
                    )
                    for it in crossed:
                        self._upsert_retry(retry, it.order, attempts=0)
                        for entry in retry:
                            if (
                                entry["level_index"] == it.order["level_index"]
                                and entry["side"] == it.order["side"]
                            ):
                                entry["last_attempt_ms"] = 0
                    place_intents = kept
        executed = cancel_intents + place_intents
        newly_placed: dict[str, dict[str, Any]] = {}
        if executed:
            log.info(
                "执行意图 %d 笔: %s",
                len(executed),
                [
                    {"kind": i.kind, "price": i.order["price"] if i.order else i.order_id}
                    for i in executed
                ],
            )
            self.events.append(
                "orders",
                count=len(executed),
                detail=[
                    {"kind": i.kind, "price": i.order["price"] if i.order else i.order_id}
                    for i in executed
                ],
            )
            outcomes = self._place_intents(executed)
            for oc in outcomes:
                order = oc["intent"].order
                if oc["ok"] and oc["clOrdID"]:
                    newly_placed[str(oc["clOrdID"])] = {
                        "level_index": order["level_index"],
                        "side": order["side"],
                        "price": order["price"],
                        "size": order["size"],
                        "placed_at_ms": now_ms,
                    }
                    self._drop_retry(retry, order["level_index"], order["side"])
                else:
                    self._upsert_retry(retry, order, attempts=1)
        if plan["completed_rungs"]:
            self.state["completed_rungs"] += plan["completed_rungs"]
            self.state["grid_profit"] += plan["completed_rungs"] * built.spacing * self.state["size_base"]
        self.state["active"] = plan["next_active"]
        self.state["active"].update(newly_placed)
        self.state["retry_queue"] = retry
        self.state["suspect"] = suspect
        self.state["seeded"] = True
        self._last_pos_qty = pos_signed
        self._funding_estimate(close)
        self.store.save(self.state)

    def _funding_estimate(self, close: float) -> None:
        now = datetime.now(CN_TZ)
        hour_key = now.strftime("%Y%m%d%H")
        if hour_key == self._last_funding_hour:
            return
        self._last_funding_hour = hour_key
        pos = self._safe_position()
        qty = abs(pos["quantity"]) if pos else 0.0
        if qty > 0:
            self.state["funding_estimate"] += qty * close * HOURLY_FUNDING_BASELINE

    def flatten_session(self) -> None:
        weekly_keep = {
            k: self.state.get(k)
            for k in (
                "weekly_decision",
                "weekly_rng72",
                "weekly_er24",
                "weekly_week_start",
                "cooldown_until_ms",
                "stop_week_close",
            )
        }
        if self.cfg.grid_mode == "range_weekly":
            try:
                klines = self.client.fetch_closed_klines("15m", limit=2)
                if klines:
                    weekly_keep["prev_week_close"] = klines[-1]["close"]
            except SodexApiError:
                pass

        if not self.cfg.dry_run:
            local_ids = {str(identity) for identity in (self.state.get("active") or {})}
            outcome = self._close_live_transaction(
                "会话结束平仓",
                expected_clord_ids=local_ids,
            )
        else:
            log.info("[DRY] 会话结束：仅结算本地模拟状态，不发送撤单或平仓写请求")
            outcome = {
                "ok": True,
                "close_confirmed": True,
                "cancels_confirmed": True,
                "orders_confirmed_absent": True,
            }

        if not outcome["ok"]:
            self.state["loss_of_control"] = True
            self.state["close_pending"] = True
            self.store.save(self.state)
            self.phase = "flattening"
            self.events.append(
                "grid_loss_of_control",
                reason="session_end",
                close_confirmed=outcome["close_confirmed"],
                cancels_confirmed=outcome["cancels_confirmed"],
                orders_confirmed_absent=outcome["orders_confirmed_absent"],
            )
            self.notifier.send(
                "⚠️ grid_loss_of_control",
                "会话结束清理未确认完成 "
                f"close_confirmed={outcome['close_confirmed']} "
                f"cancels_confirmed={outcome['cancels_confirmed']} "
                f"orders_confirmed_absent={outcome['orders_confirmed_absent']}，本地状态已保留",
            )
            return

        balance_now = self._safe_balance()
        base = self.state.get("session_start_pnl_base")
        pnl = (balance_now - base) if (balance_now is not None and base is not None) else None
        self.notifier.session_end(
            f"往返={self.state['completed_rungs']} 网格利润≈{self.state['grid_profit']:.2f}U "
            f"资金费≈{self.state['funding_estimate']:.3f}U 会话盈亏={pnl if pnl is not None else 'n/a'}U"
        )
        self.ledger.add(
            {
                "session_key": self.state.get("session_key", ""),
                "start": self.session_start.isoformat(timespec="minutes") if self.session_start else "",
                "end": self.session_end.isoformat(timespec="minutes") if self.session_end else "",
                "anchor": self.state.get("anchor_mid"),
                "lower": self.state.get("lower"),
                "upper": self.state.get("upper"),
                "levels": len(self.state.get("levels") or []),
                "size_base": self.state.get("size_base"),
                "completed_rungs": self.state.get("completed_rungs", 0),
                "grid_profit": round(self.state.get("grid_profit", 0.0), 4),
                "fees_estimate": round(self.state.get("fees_estimate", 0.0), 4),
                "funding_estimate": round(self.state.get("funding_estimate", 0.0), 4),
                "pnl": round(pnl, 4) if pnl is not None else None,
                "stopped": self.state.get("stopped", False),
                "stop_reason": self.state.get("stop_reason", ""),
                "dry_run": self.cfg.dry_run,
            }
        )
        self.events.append(
            "session_end",
            rungs=self.state.get("completed_rungs", 0),
            profit=round(self.state.get("grid_profit", 0.0), 4),
            pnl=round(pnl, 4) if pnl is not None else None,
        )
        log.info(
            "会话结束 rungs=%s profit=%.2f funding=%.3f pnl=%s",
            self.state["completed_rungs"],
            self.state["grid_profit"],
            self.state["funding_estimate"],
            pnl,
        )
        self.state = default_state()
        self.state.update({k: v for k, v in weekly_keep.items() if v is not None})
        self.store.save(self.state)
        self.phase = "done"

    # ---- dashboard ----

    def update_dashboard(self, mid: float | None = None) -> None:
        s = self.state
        pos = self._safe_position()
        balance = self._safe_balance()
        base = s.get("session_start_pnl_base")
        position_qty = pos.get("quantity") if pos else None
        position_side = "flat"
        position_notional = None
        unrealized_pnl = pos.get("unrealized_pnl") if pos else None
        price_for_pnl = mid
        if position_qty:
            qty_f = float(position_qty)
            position_side = "long" if qty_f > 0 else "short"
            try:
                tk = self.client.get_ticker()
                live = tk.get("mid") or tk.get("last")
                if live:
                    price_for_pnl = float(live)
            except SodexApiError:
                pass
            if price_for_pnl:
                position_notional = abs(qty_f) * price_for_pnl
                if unrealized_pnl is None and pos.get("entry_price"):
                    unrealized_pnl = (price_for_pnl - float(pos["entry_price"])) * qty_f
        equity = None
        session_pnl = None
        if balance is not None:
            equity = balance + (float(unrealized_pnl) if unrealized_pnl is not None else 0.0)
            if base is not None:
                session_pnl = equity - base
        open_orders = 0
        expected = 0
        try:
            if not self.cfg.dry_run:
                open_orders = len(self._fetch_open_orders())
            else:
                open_orders = len(s.get("active") or {})
        except SodexApiError:
            pass
        expected = len(s.get("levels") or [])
        ladder = []
        levels = s.get("levels") or []
        active = s.get("active") or {}
        for i, lvl in enumerate(levels):
            side = ""
            state = ""
            for a in active.values():
                if a.get("level_index") == i:
                    side = "buy" if a.get("side") == SIDE_BUY else "sell"
                    state = "order"
            width = 4
            if mid and lvl:
                width = max(4, min(120, abs(lvl - mid) / (s.get("upper", 1) - s.get("lower", 1) or 1) * 240))
            ladder.append({"price": lvl, "side": side, "state": state, "width": round(width, 1), "is_mid": False})
        if levels and mid:
            nearest = min(levels, key=lambda x: abs(x - mid))
            for row in ladder:
                if row["price"] == nearest:
                    row["is_mid"] = True
        self.dashboard.update_snapshot(
            {
                "symbol": self.cfg.symbol,
                "dry_run": self.cfg.dry_run,
                "session_key": s.get("session_key", ""),
                "phase": self.phase,
                "mid": mid,
                "anchor": s.get("anchor_mid"),
                "position": position_qty,
                "position_side": position_side,
                "position_notional": position_notional,
                "unrealized_pnl": unrealized_pnl,
                "entry_price": pos.get("entry_price") if pos else None,
                "liquidation_price": pos.get("liquidation_price") if pos else None,
                "open_orders": open_orders,
                "expected_orders": expected,
                "completed_rungs": s.get("completed_rungs", 0),
                "grid_profit": s.get("grid_profit", 0.0),
                "fees_estimate": s.get("fees_estimate", 0.0),
                "funding_estimate": s.get("funding_estimate", 0.0),
                "session_pnl": session_pnl,
                "equity": equity,
                "balance": balance,
                "lower": s.get("lower"),
                "upper": s.get("upper"),
                "next_session": (
                    self.session_start.isoformat(timespec="minutes")
                    if self.session_start
                    else ""
                ),
                "session_end": (
                    self.session_end.isoformat(timespec="minutes")
                    if self.session_end
                    else ""
                ),
                "stop_reason": s.get("stop_reason", ""),
                "weekly": {
                    "decision": s.get("weekly_decision", ""),
                    "rng72": s.get("weekly_rng72"),
                    "er24": s.get("weekly_er24"),
                    "week_start": s.get("weekly_week_start", ""),
                    "cooldown_until_ms": s.get("cooldown_until_ms", 0),
                    "stop_week_close": s.get("stop_week_close"),
                },
                "lockdown": {
                    "long_locked": (
                        position_qty is not None
                        and float(position_qty) >= self.cfg.lock_levels * (s.get("size_base") or 0.0)
                    ),
                    "short_locked": (
                        position_qty is not None
                        and float(position_qty) <= -self.cfg.lock_levels * (s.get("size_base") or 0.0)
                    ),
                    "frozen": len(s.get("frozen_orders") or {}),
                },
                "ladder": ladder,
                "fill_missing": s.get("fill_missing"),
                "events": self.events.recent(20),
                "history": self.ledger.all()[-30:],
                "updated_at": datetime.now(CN_TZ).isoformat(),
            }
        )

    # ---- main loop ----

    def _run_tick(self) -> None:
        now = datetime.now(CN_TZ)
        try:
            if self.phase == "idle" and now >= self.session_start:
                self.deploy()
            elif self.phase in ("active", "stopped", "flattening") and now >= self.session_end:
                self.flatten_session()
            elif self.phase == "active":
                self.tick_active()
            elif self.phase == "done":
                self.session_start, self.session_end = self._boundaries(self.session_end)
                self.phase = "idle"
            elif self.phase == "skipped" and now >= self.session_end:
                self.session_start, self.session_end = self._boundaries(self.session_end)
                self.phase = "idle"
            self._consecutive_errors = 0
            if self.maintenance:
                self.maintenance = False
                self.notifier.send("🔧 维护结束", "API 已恢复")
            touch_heartbeat(self.cfg.data_dir)
        except Exception as exc:  # noqa: BLE001
            self._consecutive_errors += 1
            log.error("tick 失败(%s): %s", self._consecutive_errors, exc, exc_info=True)
            if self._consecutive_errors >= 2 and not self.maintenance:
                self.maintenance = True
                pos = self._safe_position()
                self.notifier.send(
                    "🔧 维护模式",
                    f"API 异常: {str(exc)[:200]}\n持仓={'有' if pos and abs(pos['quantity']) > 1e-9 else '无'}",
                )
            if self._consecutive_errors >= 2:
                time.sleep(30)
        mid = None
        try:
            klines = self.client.fetch_closed_klines("15m", limit=2)
            if klines:
                mid = klines[-1]["close"]
        except SodexApiError:
            pass
        self.update_dashboard(mid)

    def run(self) -> None:
        lock = acquire_lock(self.cfg.data_dir)
        if self.cfg.fresh_start:
            self.state = default_state()
            self.store.save(self.state)
            log.info("FRESH_START=1：已清除旧状态，重新锚定")
        self.startup()
        self.notifier.startup(
            f"dry_run={self.cfg.dry_run}\nsymbol={self.cfg.symbol}\nnotional={self.cfg.grid_notional}U lev={self.cfg.leverage}x"
        )
        now = datetime.now(CN_TZ)
        if self._state_is_recent_active():
            start_ms = self.state.get("session_start_ms") or 0
            end_ms = self.state.get("session_end_ms") or 0
            if end_ms > start_ms > 0:
                self.session_start = datetime.fromtimestamp(start_ms / 1000.0, tz=CN_TZ)
                self.session_end = datetime.fromtimestamp(end_ms / 1000.0, tz=CN_TZ)
            else:
                self.session_start, self.session_end = self._boundaries(
                    datetime.fromtimestamp(self.state["deployed_at_ms"] / 1000.0, tz=CN_TZ)
                )
            self.phase = "stopped" if self.state.get("stopped") else "active"
            log.info("恢复会话 %s phase=%s", self.state["session_key"], self.phase)
        elif self.cfg.start_now and self.cfg.grid_mode != "range_weekly":
            self.session_start = now
            self.session_end = immediate_session_end(
                now, self.cfg.session_duration_hours, self.cfg.session_end_hour
            )
            log.info("立即启动模式: %s -> %s (duration=%sh)", self.session_start, self.session_end, self.cfg.session_duration_hours)
        else:
            self.session_start, self.session_end = self._boundaries(now)
        log.info("下一会话: %s -> %s", self.session_start, self.session_end)

        tick_thread = threading.Thread(target=self._run_tick, daemon=True)
        tick_thread.start()
        while self.running:
            tick_thread.join(timeout=300)
            if tick_thread.is_alive():
                log.critical(
                    "本轮 tick 超过 300 秒未完成，已跳过；检查网络/代理（线程泄漏，注意观察）"
                )
                self.events.append("tick_timeout", timeout_seconds=300)
                continue
            active = threading.active_count()
            if active > 50:
                log.warning("线程数偏高(%d)，留意资源占用", active)
            time.sleep(self.cfg.tick_ms / 1000.0)
            tick_thread = threading.Thread(target=self._run_tick, daemon=True)
            tick_thread.start()

        if self._exit_flatten and not self.cfg.dry_run:
            try:
                local_ids = {str(identity) for identity in (self.state.get("active") or {})}
                outcome = self._close_live_transaction(
                    "退出清理",
                    expected_clord_ids=local_ids,
                )
                if not outcome["ok"]:
                    self.state["loss_of_control"] = True
                    self.state["close_pending"] = True
                    self.store.save(self.state)
                    self.events.append(
                        "grid_loss_of_control",
                        reason="exit_cleanup",
                        close_confirmed=outcome["close_confirmed"],
                        cancels_confirmed=outcome["cancels_confirmed"],
                        orders_confirmed_absent=outcome["orders_confirmed_absent"],
                    )
                    log.error("退出清理未确认完成，保留本地状态: %s", outcome)
            except Exception as exc:  # noqa: BLE001
                log.error("退出清理失败: %s", exc)
        lock.unlink(missing_ok=True)
        log.info("已退出")


def main() -> None:
    cfg = load_config()
    setup_logging(cfg.data_dir)
    errors = cfg.validate()
    if errors:
        raise SystemExit("配置错误:\n" + "\n".join(f"  - {e}" for e in errors))

    parser = argparse.ArgumentParser(description="Weekend grid bot")
    parser.add_argument("--start-now", action="store_true", help="立即部署（不等会话开始时间）")
    parser.add_argument("--duration-hours", type=float, default=None, help="立即模式的会话时长（小时）")
    parser.add_argument("--flatten-now", action="store_true", help="立即撤单+平仓后退出")
    parser.add_argument("--fresh", action="store_true", help="忽略旧状态，重新锚定当前价格")
    parser.add_argument("--flatten-on-exit", action="store_true", help="优雅退出时先撤单+平仓")
    parser.add_argument("--dry-run", action="store_true", help="只读模拟：只打印下单意图，不产生真实订单")
    parser.add_argument("--side", choices=["long", "neutral"], default=None, help="网格方向（默认 settings.env 的 GRID_SIDE）")
    args = parser.parse_args()
    if args.start_now:
        cfg.start_now = True
    if args.duration_hours is not None:
        cfg.session_duration_hours = args.duration_hours
    if args.fresh:
        cfg.fresh_start = True
    if args.flatten_on_exit:
        cfg.flatten_on_exit = True
    if args.dry_run:
        cfg.dry_run = True
    if args.side:
        cfg.grid_side = args.side
    if args.flatten_now:
        flatten_now(cfg)
        return
    try:
        (cfg.data_dir / "launch_cmd.txt").write_text(
            " ".join(sys.argv[1:] or []), encoding="utf-8"
        )
    except OSError:
        pass

    bot = WeekendGridBot(cfg)

    def _signal(_sig, _frame) -> None:
        log.info("收到信号，优雅退出")
        bot.stop()

    signal.signal(signal.SIGINT, _signal)
    signal.signal(signal.SIGTERM, _signal)
    try:
        bot.start()
        bot.run()
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("运行异常: %s", exc)
        raise


def flatten_now(cfg: Config) -> None:
    """Manual emergency cleanup: cancel all orders + flatten position, then exit."""
    if cfg.dry_run:
        log.info("[DRY] 手动平仓预览：不会撤单、不会平仓")
        return
    if not cfg.live_confirm:
        raise SystemExit("拒绝手动实盘平仓：需要 LIVE_CONFIRM=YES（且 DRY_RUN=0）")

    lock = acquire_lock(cfg.data_dir)
    try:
        log.info("手动平仓模式")
        bot = WeekendGridBot(cfg)
        bot.symbol_id, _ = bot.client.resolve_symbol_id()
        local_ids = {str(identity) for identity in (bot.state.get("active") or {})}
        outcome = bot._close_live_transaction(
            "手动平仓",
            expected_clord_ids=local_ids,
        )
        if not outcome["ok"]:
            raise SystemExit(
                "手动平仓未确认完成："
                f"close_confirmed={outcome['close_confirmed']} "
                f"cancels_confirmed={outcome['cancels_confirmed']} "
                f"orders_confirmed_absent={outcome['orders_confirmed_absent']}"
            )
        log.info("手动平仓完成")
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
