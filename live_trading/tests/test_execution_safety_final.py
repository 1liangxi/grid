from __future__ import annotations

from decimal import Decimal

import pytest

from live_trading.execution import ExecutionState, SodexExecutionLayer
from live_trading.tests.test_execution_safety_followup import (
    CancelClient,
    StopExecution,
    cancel_layer,
    order,
    stop_engine,
    stop_order,
)
from weekend_grid_bot.grid import build_absolute_grid
from weekend_grid_bot.sodex_client import SIDE_BUY


@pytest.mark.parametrize("tick", [1, 0.05])
def test_absolute_grid_levels_remain_distinct_and_on_tick(tick):
    grid = build_absolute_grid(100.0, 108.0, 9, tick=tick)

    assert len(grid.levels) == 9
    tick_d = Decimal(str(tick))
    assert all(
        (Decimal(str(level)) / tick_d)
        == (Decimal(str(level)) / tick_d).to_integral_value()
        for level in grid.levels
    )


def test_grid_shutdown_confirmation_rejects_unknown_residual_order():
    captured = order("grid-a")
    unknown = order("manual-new")
    layer, _ = cancel_layer(
        [[captured], [unknown], [unknown], [unknown], [unknown], [unknown], [unknown]],
        CancelClient(),
    )

    assert layer.cancel_and_confirm_open_orders("ETH", delay=0) is False


class FilledCloseStillOpenClient:
    def order_history_by_clord_id(self, identity):
        return {
            "clOrdID": identity,
            "status": "FILLED",
            "executed_qty": 0.7,
        }

    def recent_trades(self, limit=100):
        return [{"clOrdID": "close-1", "quantity": "0.7"}]

    def position_info(self, symbol_id):
        return {"quantity": 0.2, "entry_price": 100.0}


def test_matching_close_fill_cannot_override_explicit_nonzero_position():
    client = FilledCloseStillOpenClient()
    layer = object.__new__(SodexExecutionLayer)
    state = ExecutionState("ETH", client, 11, {"tickSize": "0.05"})

    assert layer._confirm_flat_position(
        state,
        close_cl_ord_id="close-1",
        requested_quantity=0.7,
        attempts=1,
        stable_zero=1,
        delay=0,
    ) is False


def test_global_stop_with_omitted_quantity_covers_full_position():
    execution = StopExecution([])
    engine = stop_engine(execution)
    global_stop = stop_order("wkg-sl-global", qty=0.0)

    assert engine._stop_order_matches("ETH", engine.trend_leg, global_stop) is True


class FailedReplacementExecution(StopExecution):
    def place_stop_loss(self, coin, stop, quantity=None, **kwargs):
        raise RuntimeError("replacement rejected")

    def emergency_flatten_known(self, coin, side, quantity):
        self.flattened = True
        return False


def test_failed_replacement_does_not_cancel_existing_protective_stop():
    old_stop = stop_order("wkg-sl-old", stop=90.0)
    execution = FailedReplacementExecution([old_stop])
    engine = stop_engine(execution)

    engine._ensure_trend_stop("ETH")

    assert [value["clOrdID"] for value in execution.orders] == ["wkg-sl-old"]
    assert execution.flattened is True
    assert engine.trend_leg is not None
    assert engine.account_safety_latched is True
