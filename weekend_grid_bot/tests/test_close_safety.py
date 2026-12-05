from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from weekend_grid_bot.bot import WeekendGridBot, flatten_now
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL, SodexApiError
from weekend_grid_bot.state import default_state


class Recorder:
    def __init__(self):
        self.items: list[tuple[tuple, dict]] = []

    def append(self, *args, **kwargs):
        self.items.append((args, kwargs))

    def add(self, payload):
        self.items.append(((payload,), {}))

    def send(self, *args, **kwargs):
        self.items.append((args, kwargs))

    def stop(self, *args, **kwargs):
        self.items.append((args, kwargs))

    def session_end(self, *args, **kwargs):
        self.items.append((args, kwargs))


class Store:
    def __init__(self):
        self.saved: list[dict] = []

    def save(self, state):
        self.saved.append(dict(state))


class DryStopClient:
    def fetch_closed_klines(self, *_args, **_kwargs):
        return [{"close": 90.0}]

    def position_info(self, *_args, **_kwargs):
        raise AssertionError("dry-run stop must not query position before the zero-write branch")

    def cancel_order(self, *_args, **_kwargs):
        raise AssertionError("dry-run must never cancel")

    def place_market_order(self, *_args, **_kwargs):
        raise AssertionError("dry-run must never flatten")


class DryFlattenClient:
    def available_balance(self):
        return 100.0

    def position_info(self, *_args, **_kwargs):
        raise AssertionError("dry-run session close must not query position for a write path")

    def get_open_orders(self):
        raise AssertionError("dry-run session close must not fetch orders for cancellation")

    def cancel_order(self, *_args, **_kwargs):
        raise AssertionError("dry-run must never cancel")

    def place_market_order(self, *_args, **_kwargs):
        raise AssertionError("dry-run must never flatten")


class FillDuringCancelClient:
    """Exchange fixture: the working limit order fills exactly when cancel races it."""

    def __init__(self, fill_quantity: float):
        self.position = 0.0
        self.fill_quantity = float(fill_quantity)
        self.orders = [{"clOrdID": "order-1", "orderID": "exchange-1"}]
        self.market_sides: list[int] = []
        self.place_orders_calls = 0

    def resolve_symbol_id(self):
        return 1, {}

    def get_open_orders(self):
        return list(self.orders)

    @staticmethod
    def _unwrap_list(payload):
        return payload

    @staticmethod
    def normalize_order(order):
        return dict(order)

    def cancel_order(self, _symbol_id, _order):
        if self.orders:
            self.orders = []
            self.position = self.fill_quantity

    def position_info(self, _symbol_id):
        return {"quantity": self.position}

    def place_market_order(
        self,
        *,
        symbol_id,
        side,
        quantity,
        reduce_only,
        cl_ord_id,
    ):
        assert symbol_id == 1
        assert reduce_only is True
        assert quantity > 0
        assert cl_ord_id
        self.market_sides.append(side)
        self.position = 0.0
        return {"ok": True}

    def available_balance(self):
        return 100.0

    def fetch_closed_klines(self, *_args, **_kwargs):
        raise AssertionError("deploy must be blocked before market-data access")

    def place_orders(self, *_args, **_kwargs):
        self.place_orders_calls += 1
        raise AssertionError("deploy must not place orders while close state is unresolved")


class PositionUnknownAfterCancelClient(FillDuringCancelClient):
    def __init__(self):
        super().__init__(1.0)
        self.cancelled = False

    def cancel_order(self, symbol_id, order):
        super().cancel_order(symbol_id, order)
        self.cancelled = True

    def position_info(self, _symbol_id):
        if self.cancelled:
            raise SodexApiError("position unavailable after cancel")
        return {"quantity": 0.0}


class CancelNeverConfirmsClient(FillDuringCancelClient):
    def __init__(self):
        super().__init__(0.0)

    def cancel_order(self, _symbol_id, _order):
        raise SodexApiError("cancel rejected")


class UnstableFlatClient(FillDuringCancelClient):
    def __init__(self):
        super().__init__(0.0)
        self.orders = []
        self.position_reads = [0.0, 0.0, 0.0, 1.0]

    def position_info(self, _symbol_id):
        if self.position_reads:
            return {"quantity": self.position_reads.pop(0)}
        return {"quantity": 1.0}



def make_bot(*, dry_run: bool) -> WeekendGridBot:
    bot = WeekendGridBot.__new__(WeekendGridBot)
    bot.cfg = SimpleNamespace(
        dry_run=dry_run,
        stop_buffer=0.01,
        grid_mode="absolute",
        weekly_eval_day=0,
        weekly_eval_hour=0,
        stop_cooldown_weeks=1,
    )
    bot.symbol_id = 1
    bot.state = default_state()
    bot.state.update(
        {
            "session_key": "fixture",
            "lower": 100.0,
            "upper": 110.0,
            "levels": [100.0, 105.0, 110.0],
            "seeded": True,
            "active": {
                "order-1": {"level_index": 0, "side": 1, "price": 100.0, "size": 0.1}
            },
            "completed_rungs": 2,
            "grid_profit": 1.25,
            "funding_estimate": 0.1,
            "session_start_pnl_base": 100.0,
        }
    )
    bot.store = Store()
    bot.events = Recorder()
    bot.ledger = Recorder()
    bot.notifier = Recorder()
    bot.session_start = None
    bot.session_end = None
    bot.phase = "active"
    bot._last_funding_hour = None
    return bot


def test_dry_run_stop_path_performs_zero_exchange_writes():
    bot = make_bot(dry_run=True)
    bot.client = DryStopClient()

    bot.tick_active()

    assert bot.phase == "stopped"
    assert bot.state["stopped"] is True
    assert "below" in bot.state["stop_reason"]


def test_dry_run_session_close_performs_zero_exchange_writes():
    bot = make_bot(dry_run=True)
    bot.client = DryFlattenClient()

    bot.flatten_session()

    assert bot.phase == "done"
    assert bot.state["seeded"] is False
    assert bot.state["active"] == {}
    assert len(bot.ledger.items) == 1


def test_failed_session_flatten_keeps_state_and_does_not_mark_done():
    bot = make_bot(dry_run=False)
    original_active = dict(bot.state["active"])
    bot.client = SimpleNamespace(
        position_info=lambda _symbol_id: {"quantity": 1.0},
        get_open_orders=lambda: [],
        _unwrap_list=lambda payload: payload,
        normalize_order=lambda order: order,
        available_balance=lambda: 95.0,
    )
    bot._cancel_all = lambda *_args, **_kwargs: True

    with patch("weekend_grid_bot.bot.riskmod.emergency_flatten", return_value=False):
        bot.flatten_session()

    assert bot.phase == "flattening"
    assert bot.state["active"] == original_active
    assert bot.state["seeded"] is True
    assert bot.state["loss_of_control"] is True
    assert bot.state["close_pending"] is True
    assert bot.ledger.items == []


def test_failed_session_cancel_keeps_state_and_does_not_mark_done():
    bot = make_bot(dry_run=False)
    original_active = dict(bot.state["active"])
    bot.client = SimpleNamespace(
        position_info=lambda _symbol_id: None,
        get_open_orders=lambda: [{"clOrdID": "order-1"}],
        _unwrap_list=lambda payload: payload,
        normalize_order=lambda order: order,
        available_balance=lambda: 100.0,
    )
    bot._cancel_all = lambda *_args, **_kwargs: False

    bot.flatten_session()

    assert bot.phase == "flattening"
    assert bot.state["active"] == original_active
    assert bot.state["loss_of_control"] is True
    assert bot.ledger.items == []


def test_cleanup_stale_failure_preserves_local_state():
    bot = make_bot(dry_run=False)
    bot._state_is_recent_active = lambda: False
    bot._fetch_open_orders = lambda: [{"clOrdID": "order-1"}]
    bot.client = SimpleNamespace(position_info=lambda _symbol_id: {"quantity": -1.0})
    bot._cancel_all = lambda *_args, **_kwargs: True
    original_active = dict(bot.state["active"])

    with patch("weekend_grid_bot.bot.riskmod.emergency_flatten", return_value=False):
        bot._cleanup_stale()

    assert bot.state["active"] == original_active
    assert bot.state["loss_of_control"] is True


def test_flatten_now_dry_run_returns_before_constructing_bot():
    cfg = SimpleNamespace(dry_run=True, live_confirm=False)
    with patch("weekend_grid_bot.bot.WeekendGridBot", side_effect=AssertionError("must not construct")):
        flatten_now(cfg)


def test_flatten_now_live_requires_explicit_confirmation():
    cfg = SimpleNamespace(dry_run=False, live_confirm=False)
    with patch("weekend_grid_bot.bot.WeekendGridBot", side_effect=AssertionError("must not construct")):
        try:
            flatten_now(cfg)
        except SystemExit as exc:
            assert "LIVE_CONFIRM=YES" in str(exc)
        else:
            raise AssertionError("live manual flatten must require explicit confirmation")


def test_session_close_rechecks_long_position_created_during_cancel():
    bot = make_bot(dry_run=False)
    client = FillDuringCancelClient(1.0)
    bot.client = client

    with (
        patch("weekend_grid_bot.bot.time.sleep", return_value=None),
        patch("weekend_grid_bot.risk.time.sleep", return_value=None),
    ):
        bot.flatten_session()

    assert client.market_sides == [SIDE_SELL]
    assert client.position == 0.0
    assert bot.phase == "done"
    assert bot.state["seeded"] is False
    assert bot.state["active"] == {}
    assert len(bot.ledger.items) == 1


def test_session_close_rechecks_short_position_created_during_cancel():
    bot = make_bot(dry_run=False)
    client = FillDuringCancelClient(-1.0)
    bot.client = client

    with (
        patch("weekend_grid_bot.bot.time.sleep", return_value=None),
        patch("weekend_grid_bot.risk.time.sleep", return_value=None),
    ):
        bot.flatten_session()

    assert client.market_sides == [SIDE_BUY]
    assert client.position == 0.0
    assert bot.phase == "done"


def test_position_unknown_after_cancel_preserves_session_state():
    bot = make_bot(dry_run=False)
    client = PositionUnknownAfterCancelClient()
    bot.client = client
    original_active = dict(bot.state["active"])

    with patch("weekend_grid_bot.bot.time.sleep", return_value=None):
        bot.flatten_session()

    assert bot.phase == "flattening"
    assert bot.state["active"] == original_active
    assert bot.state["loss_of_control"] is True
    assert bot.state["close_pending"] is True
    assert bot.ledger.items == []


def test_cancel_that_never_confirms_preserves_session_state():
    bot = make_bot(dry_run=False)
    client = CancelNeverConfirmsClient()
    bot.client = client
    original_active = dict(bot.state["active"])

    with patch("weekend_grid_bot.bot.time.sleep", return_value=None):
        bot.flatten_session()

    assert bot.phase == "flattening"
    assert bot.state["active"] == original_active
    assert bot.state["loss_of_control"] is True
    assert bot.state["close_pending"] is True
    assert bot.ledger.items == []


def test_single_flat_snapshot_is_not_enough_to_complete_close():
    bot = make_bot(dry_run=False)
    bot.state["active"] = {}
    bot.client = UnstableFlatClient()
    original_session_key = bot.state["session_key"]

    with patch("weekend_grid_bot.risk.time.sleep", return_value=None):
        bot.flatten_session()

    assert bot.phase == "flattening"
    assert bot.state["session_key"] == original_session_key
    assert bot.state["loss_of_control"] is True
    assert bot.ledger.items == []


def test_startup_cleanup_failure_blocks_subsequent_live_deploy():
    bot = make_bot(dry_run=False)
    bot._state_is_recent_active = lambda: False
    client = CancelNeverConfirmsClient()
    bot.client = client

    with patch("weekend_grid_bot.bot.time.sleep", return_value=None):
        bot._cleanup_stale()

    assert bot.state["loss_of_control"] is True
    assert bot.state["close_pending"] is True

    bot.deploy()

    assert client.place_orders_calls == 0
    assert bot.phase == "flattening"


def test_manual_flatten_rechecks_fill_created_during_cancel():
    bot = make_bot(dry_run=False)
    client = FillDuringCancelClient(1.0)
    bot.client = client
    bot.state["active"] = {
        "order-1": {"level_index": 0, "side": SIDE_BUY, "price": 100.0, "size": 0.1}
    }

    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        lock = data_dir / "bot.pid"
        lock.write_text("fixture", encoding="utf-8")
        cfg = SimpleNamespace(dry_run=False, live_confirm=True, data_dir=data_dir)
        with (
            patch("weekend_grid_bot.bot.WeekendGridBot", return_value=bot),
            patch("weekend_grid_bot.bot.acquire_lock", return_value=lock),
            patch("weekend_grid_bot.bot.time.sleep", return_value=None),
            patch("weekend_grid_bot.risk.time.sleep", return_value=None),
        ):
            flatten_now(cfg)

    assert client.market_sides == [SIDE_SELL]
    assert client.position == 0.0
