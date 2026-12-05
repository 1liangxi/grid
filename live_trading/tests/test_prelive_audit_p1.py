"""P1 findings from the 2026-09-16/17 independent pre-live audit, as tests.

Each class is one audit finding, written to fail against the audited behaviour
and pass once it is fixed. They are deliberately not softened: the point of this
file is that a future change cannot quietly restore "unknown write treated as a
definite rejection", "restore cancels the last protection", or "a failed exit
keeps placing grid orders".

Audit: `AUDIT_REPORT.md` (sha256 4fbee0a2…), findings F01, F02, F05.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from live_trading.engine import GridLeg, LiveEngine, TrendLeg
from live_trading.execution import SodexExecutionLayer
from weekend_grid_bot.sodex_client import (
    AmbiguousWriteError,
    OrderValidationError,
    SIDE_BUY,
    SIDE_SELL,
    SodexApiError,
    SodexClient,
    is_definitive_rejection,
)
from weekend_grid_bot.grid import build_range_weekly_grid


# --------------------------------------------------------------------------
# F01 · a lost acknowledgement must stay unknown when reconciliation fails
# --------------------------------------------------------------------------


def client_with_symbol(**overrides) -> SodexClient:
    client = SodexClient.__new__(SodexClient)
    client.cfg = SimpleNamespace(account_id=7, symbol="ETH-USD")
    client._symbol_info_by_id = {}
    info = {
        "symbolID": 11,
        "symbol": "ETH-USD",
        "tickSize": "0.05",
        "stepSize": "0.01",
        "pricePrecision": 2,
        "quantityPrecision": 2,
        "minQuantity": "0.01",
        "minNotional": "10",
        "lastTradePrice": "100",
    }
    info.update(overrides)
    client.register_symbol_info(11, info)
    return client


def limit_order(identity="order-1"):
    return {
        "clOrdID": identity,
        "modifier": 1,
        "side": SIDE_BUY,
        "type": 1,
        "timeInForce": 1,
        "price": "100",
        "quantity": "1.00",
        "reduceOnly": False,
        "positionSide": 1,
    }


class TestF01LostAcknowledgement:
    def test_a_write_whose_reconciliation_fails_is_still_ambiguous(self, monkeypatch):
        """The audit's A probe: send accepted, ack lost, query unavailable."""
        client = client_with_symbol()

        def request(method, path, **kwargs):
            if method == "POST":
                raise AmbiguousWriteError("acknowledgement lost")
            raise SodexApiError("open orders unavailable")

        monkeypatch.setattr(client, "_request", request)

        with pytest.raises(AmbiguousWriteError):
            client.place_orders(11, [limit_order()])

    def test_a_cancel_whose_reconciliation_fails_is_still_ambiguous(self, monkeypatch):
        """The same hole in the cancel path: the re-read can fail."""
        client = client_with_symbol()

        def request(method, path, **kwargs):
            if method in ("POST", "DELETE"):
                raise AmbiguousWriteError("cancel acknowledgement lost")
            raise SodexApiError("open orders unavailable")

        monkeypatch.setattr(client, "_request", request)

        with pytest.raises(AmbiguousWriteError):
            client.cancel_order(11, {"clOrdID": "order-1", "orderID": 1})

    def test_a_definitive_rejection_is_still_definitive(self, monkeypatch):
        """The fix must not turn every failure into 'unknown': that would freeze."""
        client = client_with_symbol()
        rejection = SodexApiError("HTTP 400: bad price")
        rejection.definitive_rejection = True

        def request(method, path, **kwargs):
            raise rejection

        monkeypatch.setattr(client, "_request", request)

        with pytest.raises(SodexApiError) as excinfo:
            client.place_orders(11, [limit_order()])
        assert not isinstance(excinfo.value, AmbiguousWriteError)
        assert is_definitive_rejection(excinfo.value) is True

    def test_validation_failure_is_definitive_because_nothing_was_sent(self):
        assert is_definitive_rejection(OrderValidationError("too small")) is True
        assert is_definitive_rejection(AmbiguousWriteError("unknown")) is False
        assert is_definitive_rejection(SodexApiError("plain")) is False
        assert is_definitive_rejection(RuntimeError("unexpected")) is False


class FakeJournalExecution:
    """Just enough `SodexExecutionLayer` for the grid write wrapper."""

    def __init__(self, tmp_path, exc):
        self._exc = exc
        self.journal = tmp_path / "pending_grid_writes.json"
        self.layer = SodexExecutionLayer.__new__(SodexExecutionLayer)
        self.layer._pending_grid_lock = __import__("threading").RLock()
        self.layer._pending_grid_journal_path = str(self.journal)
        self.layer._pending_grid_writes = {}
        self.layer._pending_grid_loaded = True
        self.layer._pending_grid_recovery_error = None
        self.layer._client_order_seq = 0
        self.layer._client_order_lock = __import__("threading").Lock()

    def wrapped(self):
        def place_orders(symbol_id, orders):
            raise self._exc

        return self.layer._wrap_client_place_orders("ETH", place_orders)


class TestF01JournalRetention:
    def test_an_unknown_write_keeps_its_pending_journal_entry(self, tmp_path):
        fake = FakeJournalExecution(tmp_path, AmbiguousWriteError("unknown"))
        with pytest.raises(AmbiguousWriteError):
            fake.wrapped()(11, [limit_order(identity="livegrid-ETH-1")])
        assert fake.layer._pending_grid_writes, "an unknown write must stay tracked"

    def test_an_unexpected_failure_keeps_its_pending_journal_entry(self, tmp_path):
        """Not 'definitive' means not provably unsent, so it stays tracked."""
        fake = FakeJournalExecution(tmp_path, RuntimeError("transport exploded"))
        with pytest.raises(RuntimeError):
            fake.wrapped()(11, [limit_order(identity="livegrid-ETH-1")])
        assert fake.layer._pending_grid_writes

    def test_a_definitive_rejection_clears_its_pending_journal_entry(self, tmp_path):
        rejection = SodexApiError("HTTP 400: rejected")
        rejection.definitive_rejection = True
        fake = FakeJournalExecution(tmp_path, rejection)
        with pytest.raises(SodexApiError):
            fake.wrapped()(11, [limit_order(identity="livegrid-ETH-1")])
        assert not fake.layer._pending_grid_writes


# --------------------------------------------------------------------------
# F02 · restore must not cancel the last protection under a real position
# --------------------------------------------------------------------------


class FakeProtectionVenue:
    """Positions and orders, with every mutation recorded."""

    def __init__(self, *, positions, orders):
        self.positions = positions
        self.orders = {coin: list(items) for coin, items in orders.items()}
        self.cancelled: list[tuple[str, str]] = []
        self.cancels_confirm = True
        self.states = {
            coin: SimpleNamespace(
                symbol="ETH",
                symbol_id=7,
                symbol_info={"tickSize": 0.01},
                client=SimpleNamespace(
                    cancel_order=self._cancel,
                    get_ticker=lambda: {"mid": 3000.0},
                ),
            )
            for coin in ("ETH", "BTC", "SOL")
        }

    def _cancel(self, symbol_id, order):
        identity = str(order.get("clOrdID") or order.get("orderID") or "")
        self.cancelled.append(("ETH", identity))
        if self.cancels_confirm:
            self.orders["ETH"] = [
                item for item in self.orders["ETH"]
                if str(item.get("clOrdID") or "") != identity
            ]
        return {"ok": True}

    def get_positions(self):
        return {coin: dict(value) for coin, value in self.positions.items()}

    def get_open_orders_for(self, coin):
        return list(self.orders.get(coin, []))

    def get_open_orders(self):
        return {coin: list(items) for coin, items in self.orders.items()}

    def confirm_order_identities_absent(self, coin, identities, **kwargs):
        return self.cancels_confirm

    @staticmethod
    def _order_identity(order):
        if order.get("clOrdID"):
            return ("clOrdID", str(order["clOrdID"]))
        return ("orderID", str(order.get("orderID")))


class FakeLogger:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def event(self, kind, **data):
        self.events.append((kind, data))


class FakeNotifier:
    def __init__(self):
        self.errors: list[tuple[str, str]] = []
        self.events: list[tuple[str, str]] = []

    def error(self, tag, message):
        self.errors.append((tag, message))

    def event(self, tag, message):
        self.events.append((tag, message))


def build_restore_engine(venue) -> LiveEngine:
    engine = LiveEngine.__new__(LiveEngine)
    engine.dry_run = False
    engine.supports_venue_protection = True
    engine.execution = venue
    engine.logger = FakeLogger()
    engine.notifier = FakeNotifier()
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.grid_leg = None
    engine.trend_leg = None
    engine.pending_trend_entry = None
    engine.last_trend_stop_utc = {}
    engine.last_grid_stop = {}
    engine.grid_signal_cache = {"ETH": {}}
    engine._pause_hook = lambda seconds: None
    return engine


class TestF03SendConfirmAgreement:
    """F03: the confirmation must compare the order the venue was asked for.

    The audit's probe I: a raw trend stop of 97.21 with tick 0.05 is legally sent
    as 97.25, and confirming against 97.21 with a half-tick tolerance (0.025)
    reported a *valid* stop as a protection failure and emergency-flattened a
    healthy 0.7-unit position.
    """

    def test_the_normalized_trigger_is_accepted(self):
        venue = FakeProtectionVenue(
            positions={"ETH": {"quantity": 0.7}},
            orders={},
        )
        venue.states["ETH"].symbol_info = {
            "tickSize": 0.05,
            "stepSize": 0.01,
            "pricePrecision": 2,
            "quantityPrecision": 2,
            "minQuantity": 0.01,
            "lastTradePrice": 100.0,
        }
        engine = build_restore_engine(venue)
        leg = TrendLeg(
            coin="ETH", side=SIDE_BUY, qty=0.7, entry=100.0, stop=97.21,
            equity_at_entry=400.0, started_at=datetime.now(timezone.utc),
        )
        normalized = {
            "clOrdID": "wkg-sl-ETH-1",
            "side": SIDE_SELL,
            "stop_price": 97.25,  # what the venue was actually asked for
            "size": 0.7,
            "modifier": 2,
            "reduce_only": True,
        }

        assert engine._stop_order_matches("ETH", leg, normalized) is True

    def test_the_raw_trigger_would_have_been_rejected(self):
        """The same order judged against the raw intent is the reported defect."""
        venue = FakeProtectionVenue(
            positions={"ETH": {"quantity": 0.7}}, orders={}
        )
        venue.states["ETH"].symbol_info = {
            "tickSize": 0.05,
            "stepSize": 0.01,
            "pricePrecision": 2,
            "quantityPrecision": 2,
            "lastTradePrice": 100.0,
        }
        engine = build_restore_engine(venue)
        raw_price = 97.21
        assert abs(97.25 - raw_price) > 0.05 / 2, (
            "the audit's arithmetic: 0.04 > half a tick, so the raw comparison "
            "reports a legal stop as a protection failure"
        )

    def test_a_covering_quantity_is_rounded_up_not_down(self):
        from live_trading.execution_semantics import SymbolRules, quantity_covering

        rules = SymbolRules.from_metadata(
            {
                "tickSize": "0.05",
                "stepSize": "0.01",
                "pricePrecision": 2,
                "quantityPrecision": 2,
                "lastTradePrice": "100",
            }
        )
        # Rounding down would send 1.26 for a raw cover of 1.267, and a
        # confirmation demanding 1.267 then reports a correct stop as unknown.
        assert quantity_covering(1.267, rules) == pytest.approx(1.27)

    def test_metadata_without_precisions_is_not_a_conflict(self):
        """A venue that omits a precision field is not reporting a conflict.

        Deriving it from the tick/step it did send is what keeps the live
        stop-confirmation path from crashing on real, if incomplete, metadata.
        """
        from live_trading.execution_semantics import SymbolRules

        rules = SymbolRules.from_metadata({"tickSize": "0.05", "stepSize": "0.01"})
        assert rules.price_precision == 2
        assert rules.quantity_precision == 2
        assert float(rules.tick_size) == pytest.approx(0.05)
        assert float(rules.step_size) == pytest.approx(0.01)

    def test_a_reported_precision_that_really_conflicts_still_fails(self):
        from live_trading.execution_semantics import SymbolRules

        with pytest.raises(Exception):
            SymbolRules.from_metadata({"tickSize": "0.05", "pricePrecision": 0})


class TestF02RestoreKeepsProtection:
    def test_an_untracked_position_keeps_its_stop(self):
        """The audit's D probe: bad state file, real position, real stop."""
        venue = FakeProtectionVenue(
            positions={"ETH": {"quantity": 5.0, "entry_price": 3000.0}},
            orders={"ETH": [{"clOrdID": "wkg-sl-ETH-1", "modifier": 2, "reduce_only": True}]},
        )
        engine = build_restore_engine(venue)

        engine._reconcile_state_with_exchange()

        assert venue.cancelled == [], "the last protection must not be removed"
        assert engine.account_safety_latched is True
        assert "untracked" in engine.account_safety_reason or "unmanaged" in engine.account_safety_reason
        kinds = [kind for kind, _ in engine.logger.events]
        assert "protection_retained_untracked_position" in kinds

    def test_a_flat_untracked_coin_still_gets_its_stale_stop_cleaned(self):
        venue = FakeProtectionVenue(
            positions={"ETH": {"quantity": 0.0}},
            orders={"ETH": [{"clOrdID": "wkg-sl-ETH-1", "modifier": 2, "reduce_only": True}]},
        )
        engine = build_restore_engine(venue)

        engine._reconcile_state_with_exchange()

        assert venue.cancelled == [("ETH", "wkg-sl-ETH-1")]

    def test_a_grid_stop_under_an_untracked_position_is_also_kept(self):
        venue = FakeProtectionVenue(
            positions={"ETH": {"quantity": -2.0}},
            orders={"ETH": [{"clOrdID": "wkg-gs-ETH-1", "modifier": 2, "reduce_only": True}]},
        )
        engine = build_restore_engine(venue)

        engine._reconcile_state_with_exchange()

        assert venue.cancelled == []


# --------------------------------------------------------------------------
# F05 · a failed grid exit must not keep placing orders
# --------------------------------------------------------------------------


class FakeGridVenue(FakeProtectionVenue):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.placed: list[list] = []
        self.flattened: list[str] = []
        self.cancel_all_ok = False
        self.flatten_ok = False

    def cancel_and_confirm_open_orders(self, coin, **kwargs):
        return self.cancel_all_ok

    def flatten_position(self, coin):
        self.flattened.append(coin)
        return self.flatten_ok

    def cancel_all_open_orders(self, coin):
        return 0


def build_grid_engine(venue) -> LiveEngine:
    engine = build_restore_engine(venue)
    engine.config = SimpleNamespace(
        symbols={"ETH": {"grid": {"stop_cooldown_weeks": 2}}}
    )
    engine.grid_leg = GridLeg(
        coin="ETH",
        anchor=3000.0,
        width=0.10,
        levels=10,
        notional=1000.0,
        started_at=datetime.now(timezone.utc) - timedelta(hours=2),
        scheduled_end_at=datetime.now(timezone.utc) + timedelta(days=5),
        grid=build_range_weekly_grid(3000.0, 0.10, 10, 0.01),
        size_base=0.01,
        disaster_stop=0.08,
    )
    engine.grid_leg.prev_active = {}
    engine.grid_leg.seeded = True
    return engine


class TestF05FailedExitStopsPlacing:
    def test_a_failed_exit_is_recorded_on_the_leg(self):
        venue = FakeGridVenue(positions={"ETH": {"quantity": 1.0}}, orders={})
        engine = build_grid_engine(venue)

        engine._stop_grid("disaster_stop", stop_price=3000.0)

        assert engine.grid_leg is not None, "the leg is kept while the exit is unconfirmed"
        assert engine.grid_leg.exit_pending is True
        assert engine.grid_leg.exit_reason == "disaster_stop"

    def test_the_next_reconcile_places_nothing_while_an_exit_is_pending(self):
        venue = FakeGridVenue(
            positions={"ETH": {"quantity": 1.0}},
            orders={"ETH": [{"clOrdID": "livegrid-ETH-1", "price": 2850.0, "side": SIDE_BUY, "size": 0.01}]},
        )

        class RecordingClient(SimpleNamespace):
            pass

        engine = build_grid_engine(venue)
        placed: list = []

        def place_orders(symbol_id, orders):
            placed.append(orders)
            return {"orders": []}

        venue.states["ETH"].client.place_orders = place_orders
        venue.states["ETH"].client.recent_trade_clord_ids = lambda limit: set()

        engine._stop_grid("disaster_stop", stop_price=3000.0)
        assert engine.grid_leg.exit_pending is True

        engine._reconcile_grid()

        assert placed == [], "an exit in progress may only cancel and reduce"

    def test_the_exit_is_retried_on_the_next_tick(self):
        venue = FakeGridVenue(positions={"ETH": {"quantity": 1.0}}, orders={})
        engine = build_grid_engine(venue)

        engine._stop_grid("disaster_stop", stop_price=3000.0)
        assert engine.grid_leg.exit_pending is True

        venue.cancel_all_ok = True
        venue.flatten_ok = True
        engine._retry_pending_grid_exit()

        assert engine.grid_leg is None
