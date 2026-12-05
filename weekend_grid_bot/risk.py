"""Risk rules: weekly-trend skip, close-based stop-out, emergency flatten."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from .sodex_client import (
    AmbiguousWriteError,
    SIDE_BUY,
    SIDE_SELL,
    SodexApiError,
    SodexClient,
)

log = logging.getLogger("weekend_grid.risk")
CN_TZ = timezone(timedelta(hours=8))


def should_skip(prior_week_gain_pct: float, skip_gain_pct: float) -> bool:
    """Skip only after strong UP weeks (down weeks bounce; backtest finding)."""
    return prior_week_gain_pct > skip_gain_pct


def check_stop(close: float, lower: float, upper: float, stop_buffer: float) -> str | None:
    """Return 'below' / 'above' / None. Uses candle CLOSE, not wicks."""
    if close < lower * (1 - stop_buffer):
        return "below"
    if close > upper * (1 + stop_buffer):
        return "above"
    return None


def prior_week_return(klines: list[dict[str, Any]]) -> float | None:
    """% change over the 7 days before the last closed candle close."""
    if len(klines) < 2:
        return None
    last = klines[-1]
    target = last["open_time_ms"] - 7 * 86_400_000
    prev = None
    for k in klines:
        if k["open_time_ms"] <= target:
            prev = k["close"]
        else:
            break
    if prev is None:
        prev = klines[0]["close"]
    return (last["close"] / prev - 1) * 100


def _prior_week_er(klines_1h: list[dict[str, Any]]) -> float | None:
    """7-day efficiency ratio of the previous complete CN week (Mon-Sun),
    derived from hourly klines. Sampling-stable: the completed week's values
    do not depend on the evaluation minute on Monday.
    """
    if len(klines_1h) < 8 * 24 + 1:
        return None
    closes_by_day: dict[Any, list[float]] = {}
    for k in klines_1h:
        dt = datetime.fromtimestamp(int(k["open_time_ms"]) / 1000, tz=CN_TZ)
        closes_by_day.setdefault(dt.date(), []).append(float(k["close"]))
    days = sorted(closes_by_day)
    if len(days) < 9:
        return None
    last_day = days[-1]
    monday = last_day - timedelta(days=last_day.weekday())
    # the prior week = the last completed week (Mon..last completed day)
    prior = [d for d in days if monday <= d <= last_day]
    if len(prior) < 5:
        return None
    closes = [closes_by_day[d][-1] for d in prior]
    prev_idx = days.index(prior[0]) - 1
    if prev_idx < 0:
        return None
    prev_close = closes_by_day[days[prev_idx]][-1]
    seq = [prev_close] + closes
    diffs = [abs(seq[i] - seq[i - 1]) for i in range(1, len(seq))]
    path = sum(diffs)
    return float(abs(seq[-1] - seq[0]) / path) if path > 0 else 0.0


def compute_d4_signal(
    klines_1h: list[dict[str, Any]],
    rng_lo: float = 0.03,
    rng_hi: float = 0.06,
    pw_er_thr: float = 0.45,
) -> dict[str, Any] | None:
    """Range detector (sampling-stable replacement): rng72 band + prior-week
    7-day efficiency ratio.

    rng72 = 72h (high-low)/close; pw_er = |net| / path over the previous
    complete CN week (Mon-Sun). Deploy when rng72 in [rng_lo, rng_hi] and
    pw_er < pw_er_thr. Returns None when there is not enough data.
    """
    if len(klines_1h) < 73:
        return None
    closes = [float(k["close"]) for k in klines_1h]
    highs = [float(k["high"]) for k in klines_1h]
    lows = [float(k["low"]) for k in klines_1h]
    last = closes[-1]
    rng72 = (max(highs[-72:]) - min(lows[-72:])) / last if last > 0 else 0.0
    pw_er = _prior_week_er(klines_1h)
    if pw_er is None:
        return None
    deploy = bool(rng_lo <= rng72 <= rng_hi and pw_er < pw_er_thr)
    return {"rng72": rng72, "pw_er": pw_er, "deploy": deploy}


def in_stop_cooldown(now_ms: int, cooldown_until_ms: int) -> bool:
    """True while a disaster stop's cooldown window is still active."""
    return bool(cooldown_until_ms and now_ms < cooldown_until_ms)


def distance_recovered(price: float, stop_close: float, dist: float) -> bool:
    """True once price has moved >= dist (fraction) away from stop close."""
    if not stop_close or stop_close <= 0:
        return True
    return abs(price / stop_close - 1) >= dist


def emergency_flatten(
    client: SodexClient,
    symbol_id: int,
    quantity: float,
    reason: str,
    notify=None,
    retries: int = 5,
    verify_timeout: float = 30.0,
    side: int = SIDE_SELL,
) -> bool:
    """Market reduceOnly close with retries, then verify zero position.

    side: SIDE_SELL closes a long (default); SIDE_BUY closes a short.
    """
    log.warning("紧急平仓: %s qty=%s", reason, quantity)
    if quantity <= 0:
        zero_observations = 0
        for attempt in range(3):
            try:
                position = client.position_info(symbol_id)
            except SodexApiError:
                return False
            if position and abs(float(position.get("quantity") or 0.0)) >= 1e-9:
                return False
            zero_observations += 1
            if zero_observations >= 3:
                return True
            if attempt < 2:
                time.sleep(0.25)
        return False
    last_err: Exception | None = None
    close_identity = f"flatten-{symbol_id}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
    try:
        client.place_market_order(
            symbol_id=symbol_id,
            side=side,
            quantity=quantity,
            reduce_only=True,
            cl_ord_id=close_identity,
        )
    except AmbiguousWriteError as exc:
        # It may already have executed. Continue to position reconciliation;
        # never send a second non-idempotent write merely because ACK was lost.
        last_err = exc
        log.error("紧急平仓响应不确定，转入持仓对账: %s", exc)
    except Exception as exc:  # noqa: BLE001
        last_err = exc
        log.error("紧急平仓被明确拒绝: %s", exc)
        if notify:
            notify("⚠️ 紧急平仓失败", f"{reason} {last_err}")
        return False

    deadline = time.time() + verify_timeout
    zero_observations = 0
    while time.time() < deadline:
        try:
            pos = client.position_info(symbol_id)
            if pos is None or abs(pos["quantity"]) < 1e-9:
                zero_observations += 1
                if zero_observations >= 3:
                    log.info("紧急平仓成功，仓位已稳定清零: %s", reason)
                    return True
                time.sleep(0.25)
                continue
            zero_observations = 0
            # 持仓数据可能有延迟/有残余：用当前实际数量补平（reduceOnly 不会反向开仓）
            residual = abs(pos["quantity"])
            close_side = SIDE_BUY if pos["quantity"] < 0 else SIDE_SELL
            try:
                client.place_market_order(
                    symbol_id=symbol_id,
                    side=close_side,
                    quantity=residual,
                    reduce_only=True,
                    cl_ord_id=(
                        f"flatten-{symbol_id}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
                    ),
                )
                log.info("紧急平仓补充平仓: 残余 %s", residual)
            except Exception as exc:  # noqa: BLE001
                log.error("补充平仓失败: %s", exc)
        except SodexApiError as exc:
            log.error("验证仓位失败: %s", exc)
        time.sleep(2)
    if notify:
        notify("⚠️ 紧急平仓后仓位未清零", f"{reason}，请人工检查账户")
    return False
