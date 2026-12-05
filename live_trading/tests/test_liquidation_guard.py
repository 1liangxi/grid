"""The liquidation guard: the invariant it asserts, and the entry it refuses.

Isolated margin liquidates when the position's loss consumes its margin, so with venue leverage `L`
liquidation needs an adverse move of about `1/L`. A stop farther away than that never fires. This was
measured as a real exposure rather than a theoretical one (findings doc §30): at 3x none of the 81 measured
trend entries is preempted, but at 5x three of the 34 from 2020-2022 would be liquidated before their stop,
and 2023-2026 has 0.34 pp of room. The engine had no guard at all, and the replay has no liquidation model.

The tests are written so that they fail if the guard is removed rather than only if it errors: every case
asserts a DECISION, and the boundary cases are placed just inside and just outside the limit.
"""

from __future__ import annotations

import math
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd

from live_trading.engine import GridLeg, LiveEngine, TrendLeg
from live_trading.risk_budget import (
    DEFAULT_LIQUIDATION_SAFETY_FRACTION,
    liquidation_guard,
)
from weekend_grid_bot.sodex_client import SIDE_BUY

UTC = timezone.utc
NOW = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)


class CaptureLog:
    """Records logger events; tolerates the notifier's `event(title, message)` signature."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def event(self, name, *args, **data):
        if args:                      # the notifier's human-readable form
            self.events.append((str(name), {"message": args[0] if args else ""}))
            return
        self.events.append((name, data))

    def error(self, *args, **kwargs):
        return None

    def reasons(self, name: str) -> list[str]:
        return [d.get("reason") for n, d in self.events if n == name]

    def find(self, name: str) -> dict | None:
        """The named event carrying guard fields if there is one, else the first of that name."""
        for event_name, data in self.events:
            if event_name == name and "liquidation_guard_allowed" in data:
                return data
        for event_name, data in self.events:
            if event_name == name:
                return data
        return None


class LiquidationGuardMathTest(unittest.TestCase):
    def test_at_one_x_every_measured_entry_passes(self) -> None:
        """The measured trend stops of both windows: 4.31 % .. 26.33 % of entry price."""
        for stop_move in (0.0431, 0.0874, 0.1227, 0.1966, 0.2633):
            guard = liquidation_guard(venue_leverage=1.0, stop_move_pct=stop_move)
            self.assertTrue(guard.allowed, f"{stop_move:.2%} must be inside the guard at 1x")

    def test_at_three_x_the_safety_buffer_refuses_the_wide_tail(self) -> None:
        """The default 0.5 buffer is stricter than liquidation itself, and deliberately so.

        At 3x the margin is `1/3`, so liquidation needs ~32.8 % and every measured entry is physically
        inside it -- but the guard also requires the stop to consume at most HALF the margin, i.e. a stop
        up to ~16.4 %. The median 12.27 % passes; the 2020-2022 tail at 26.33 % does not.
        """
        self.assertTrue(liquidation_guard(venue_leverage=3.0, stop_move_pct=0.1227).allowed)
        self.assertFalse(liquidation_guard(venue_leverage=3.0, stop_move_pct=0.2633).allowed)
        # ... and with the buffer removed, 26.33 % is inside the physical liquidation distance at 3x.
        self.assertTrue(liquidation_guard(venue_leverage=3.0, stop_move_pct=0.2633,
                                          safety_fraction=1.0).allowed)

    def test_at_five_x_the_wide_tail_is_refused(self) -> None:
        """The measured 2020-2022 tail: 26.33 % against a 20 % liquidation distance."""
        self.assertFalse(liquidation_guard(venue_leverage=5.0, stop_move_pct=0.2633).allowed)
        self.assertTrue(liquidation_guard(venue_leverage=5.0, stop_move_pct=0.0874).allowed)

    def test_the_grid_uses_its_built_inventory(self) -> None:
        """A 12.36 % grid stop with 60 % of the notional built is fine at 3x and refused at 20x."""
        self.assertTrue(
            liquidation_guard(venue_leverage=3.0, stop_move_pct=0.1236, inventory_fraction=0.6).allowed
        )
        self.assertFalse(
            liquidation_guard(venue_leverage=20.0, stop_move_pct=0.1236, inventory_fraction=0.6).allowed
        )

    def test_the_boundary_is_inclusive(self) -> None:
        """ratio == safety exactly must pass; one basis point beyond must not."""
        # ratio = stop / (1/L - mmr); with L = 4, mmr = 0.005 -> margin 0.245, so a 0.1225 stop is exact.
        exact = liquidation_guard(venue_leverage=4.0, stop_move_pct=0.1225, maintenance_margin_rate=0.005)
        self.assertAlmostEqual(exact.loss_at_stop_over_margin, 0.5, places=12)
        self.assertTrue(exact.allowed)
        beyond = liquidation_guard(venue_leverage=4.0, stop_move_pct=0.1226, maintenance_margin_rate=0.005)
        self.assertFalse(beyond.allowed)

    def test_the_default_safety_fraction_is_half_the_margin(self) -> None:
        self.assertEqual(DEFAULT_LIQUIDATION_SAFETY_FRACTION, 0.5)

    def test_maintenance_margin_tightens_the_limit(self) -> None:
        # At 5x the margin is 0.200 without a maintenance allowance and 0.195 with one, so a 9.9 % stop is
        # exactly at the 0.5 limit in the first case and just past it in the second.
        without = liquidation_guard(venue_leverage=5.0, stop_move_pct=0.099,
                                    maintenance_margin_rate=0.0)
        with_mmr = liquidation_guard(venue_leverage=5.0, stop_move_pct=0.099,
                                     maintenance_margin_rate=0.005)
        self.assertLess(with_mmr.liquidation_move_pct, without.liquidation_move_pct)
        self.assertGreater(with_mmr.loss_at_stop_over_margin, without.loss_at_stop_over_margin)
        self.assertTrue(without.allowed)
        self.assertFalse(with_mmr.allowed)

    def test_a_position_that_cannot_have_initial_margin_is_refused(self) -> None:
        guard = liquidation_guard(venue_leverage=100.0, stop_move_pct=0.01,
                                  maintenance_margin_rate=0.02)
        self.assertFalse(guard.allowed)
        self.assertEqual(guard.reason, "maintenance_margin_exceeds_initial_margin")
        self.assertTrue(math.isinf(guard.loss_at_stop_over_margin))

    def test_a_refusal_says_which_number_decided_it(self) -> None:
        guard = liquidation_guard(venue_leverage=5.0, stop_move_pct=0.2633)
        self.assertFalse(guard.allowed)
        self.assertIn("0.2633", guard.reason)
        self.assertIn("5x", guard.reason)

    def test_unusable_inputs_fail_closed(self) -> None:
        for kwargs in (
            {"venue_leverage": 0.0, "stop_move_pct": 0.05},
            {"venue_leverage": -3.0, "stop_move_pct": 0.05},
            {"venue_leverage": 3.0, "stop_move_pct": -0.01},
            {"venue_leverage": 3.0, "stop_move_pct": float("nan")},
            {"venue_leverage": 3.0, "stop_move_pct": 0.05, "inventory_fraction": 0.0},
            {"venue_leverage": 3.0, "stop_move_pct": 0.05, "inventory_fraction": 1.5},
            {"venue_leverage": 3.0, "stop_move_pct": 0.05, "maintenance_margin_rate": 1.0},
        ):
            with self.assertRaises(ValueError):
                liquidation_guard(**kwargs)


class LiquidationGuardEntryTest(unittest.TestCase):
    """The entry guard: a position whose stop cannot be reached before liquidation is not opened."""

    @staticmethod
    def _engine(*, leverage: float, safety: float | None = None) -> LiveEngine:
        engine = object.__new__(LiveEngine)
        engine._now = lambda: NOW
        engine.grid_leg = None
        engine.trend_leg = None
        engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
        engine.trend_signal_cache = {}
        engine.last_trend_stop_utc = {}
        engine.last_grid_stop = {}
        engine.account_safety_latched = False
        engine.account_safety_reason = ""
        engine.dry_run = True
        engine.persist_state = False
        engine.logger = CaptureLog()
        engine.notifier = CaptureLog()
        risk_budget: dict = {}
        if safety is not None:
            risk_budget["liquidation_safety_fraction"] = safety
        engine.config = SimpleNamespace(
            raw={
                "trend_leg": {"risk": {"risk_per_trade": 0.04, "stop_atr_mult": 2.0}},
                "risk_budget": risk_budget,
            },
            symbols={"ETH": {"grid": {"levels": 10, "lock_levels": 6, "disaster_stop": 0.06}}},
            capital_total_usd=400.0,
            leverage=leverage,
        )

        class Client:
            def get_ticker(self):
                return {"last": 100.0, "mid": 100.0}

        engine.execution = SimpleNamespace(
            clients={"ETH": Client()},
            states={"ETH": SimpleNamespace(symbol_info={"tickSize": 0.01})},
            get_positions=lambda: {"ETH": None},
            get_open_orders=lambda: {"ETH": []},
            available_margin=lambda coin=None: 400.0,
        )
        return engine

    def test_a_wide_stop_is_refused_at_five_x(self) -> None:
        """atr 13 with entry 100 is a 26 % stop: the 2020-2022 tail that liquidation would take first."""
        engine = self._engine(leverage=5.0)
        engine._start_trend("ETH", {"signal": "long", "atr": 13.0})
        self.assertIsNone(engine.trend_leg)
        self.assertIn("liquidation_risk", engine.logger.reasons("trend_skip"))
        budget = engine.logger.find("trend_risk_budget")
        self.assertIsNotNone(budget)
        self.assertFalse(budget["liquidation_guard_allowed"])
        self.assertAlmostEqual(budget["stop_move_pct"], 0.26, places=6)
        self.assertGreater(budget["loss_at_stop_over_margin"], budget["safety_fraction"])

    def test_the_same_stop_is_accepted_at_one_x(self) -> None:
        engine = self._engine(leverage=1.0)
        engine._start_trend("ETH", {"signal": "long", "atr": 13.0})
        self.assertIsNotNone(engine.trend_leg)
        self.assertNotIn("liquidation_risk", engine.logger.reasons("trend_skip"))

    def test_a_tight_stop_is_accepted_at_five_x(self) -> None:
        engine = self._engine(leverage=5.0)
        engine._start_trend("ETH", {"signal": "long", "atr": 3.0})   # 6 % stop
        self.assertIsNotNone(engine.trend_leg)
        self.assertTrue(engine.logger.find("trend_risk_budget")["liquidation_guard_allowed"])

    def test_relaxing_the_safety_fraction_admits_the_wide_stop(self) -> None:
        engine = self._engine(leverage=5.0, safety=2.0)
        engine._start_trend("ETH", {"signal": "long", "atr": 13.0})
        self.assertIsNotNone(engine.trend_leg)

    def test_the_grid_is_refused_at_a_leverage_its_stop_cannot_survive(self) -> None:
        engine = self._engine(leverage=20.0)
        engine._reconcile_grid = lambda initial=False: None
        engine._start_grid("ETH", {"deploy": True, "width": 0.06, "rng72": 0.06})
        self.assertIsNone(engine.grid_leg)
        self.assertIn("liquidation_risk", engine.logger.reasons("grid_skip"))
        self.assertEqual(engine.grid_signal_cache["ETH"]["reason"], "liquidation_risk")
        self.assertFalse(engine.logger.find("grid_risk_budget")["liquidation_guard_allowed"])

    def test_the_grid_is_accepted_at_one_x(self) -> None:
        engine = self._engine(leverage=1.0)
        engine._reconcile_grid = lambda initial=False: None
        engine._start_grid("ETH", {"deploy": True, "width": 0.06, "rng72": 0.06})
        self.assertIsNotNone(engine.grid_leg)
        self.assertTrue(engine.logger.find("grid_risk_budget")["liquidation_guard_allowed"])


class LiquidationDistanceTest(unittest.TestCase):
    """The live check: a position whose venue liquidation price is nearer than its stop is closed."""

    @staticmethod
    def _engine(*, liquidation_price, quantity=1.0, mark=100.0) -> LiveEngine:
        engine = object.__new__(LiveEngine)
        engine._now = lambda: NOW
        engine.grid_leg = None
        engine.trend_leg = TrendLeg("BTC", SIDE_BUY, 1.0, 100.0, 90.0, 400.0, NOW - timedelta(hours=1))
        engine.logger = CaptureLog()
        engine.notifier = CaptureLog()
        engine.account_safety_latched = False
        engine.account_safety_reason = ""
        engine.dry_run = True
        engine.persist_state = False
        engine.closed_with: list[str] = []
        engine._stop_trend = lambda reason: engine.closed_with.append(reason)
        engine._stop_grid = lambda reason, stop_price=None: engine.closed_with.append(reason)
        engine._risk_bars = lambda coin: pd.DataFrame({"ts_utc": [NOW], "close": [mark]})
        engine.execution = SimpleNamespace(
            get_positions=lambda: {
                "BTC": {"quantity": quantity, "liquidation_price": liquidation_price}
            }
        )
        return engine

    def test_a_nearer_liquidation_price_closes_the_leg(self) -> None:
        engine = self._engine(liquidation_price=95.0)          # 5 % away against a 10 % stop
        engine._check_liquidation_distance()
        self.assertEqual(engine.closed_with, ["liquidation_guard"])
        event = engine.logger.find("liquidation_guard")
        self.assertIsNotNone(event)
        self.assertAlmostEqual(event["distance_to_liquidation"], 0.05, places=6)
        self.assertAlmostEqual(event["distance_to_stop"], 0.10, places=6)

    def test_a_farther_liquidation_price_leaves_the_leg_alone(self) -> None:
        engine = self._engine(liquidation_price=85.0)          # 15 % away against a 10 % stop
        engine._check_liquidation_distance()
        self.assertEqual(engine.closed_with, [])
        self.assertIsNone(engine.logger.find("liquidation_guard"))

    def test_no_reported_liquidation_price_is_not_an_error(self) -> None:
        """The mock execution models no liquidation, so the check must be a no-op there."""
        engine = self._engine(liquidation_price=None)
        engine._check_liquidation_distance()
        self.assertEqual(engine.closed_with, [])

    def test_an_unusable_liquidation_price_is_ignored(self) -> None:
        for bad in (0, -1, float("nan"), "not-a-number"):
            engine = self._engine(liquidation_price=bad)
            engine._check_liquidation_distance()
            self.assertEqual(engine.closed_with, [], f"{bad!r} must not close the leg")

    def test_a_short_grid_is_measured_against_its_upper_boundary(self) -> None:
        engine = self._engine(liquidation_price=108.0, quantity=-1.0)
        engine.trend_leg = None
        engine.grid_leg = GridLeg(
            coin="BTC", anchor=100.0, width=0.04, levels=10, notional=400.0,
            started_at=NOW - timedelta(hours=1), scheduled_end_at=NOW + timedelta(days=1),
            grid=SimpleNamespace(levels=[98.0, 100.0, 102.0]), size_base=1.0,
            rng72=0.04, disaster_stop=0.06,
        )
        engine._check_liquidation_distance()
        # upper boundary = 100 * 1.02 * 1.06 = 108.12, so the stop is 8.1 % away and liquidation 8 % --
        # nearer, so the short-side boundary is what decides and the leg closes.
        self.assertEqual(engine.closed_with, ["liquidation_guard"])
        self.assertEqual(engine.logger.find("liquidation_guard")["leg_kind"], "grid")

    def test_a_flat_grid_has_nothing_to_liquidate(self) -> None:
        engine = self._engine(liquidation_price=99.0, quantity=0.0)
        engine.trend_leg = None
        engine.grid_leg = GridLeg(
            coin="BTC", anchor=100.0, width=0.04, levels=10, notional=400.0,
            started_at=NOW - timedelta(hours=1), scheduled_end_at=NOW + timedelta(days=1),
            grid=SimpleNamespace(levels=[98.0, 100.0, 102.0]), size_base=1.0,
            rng72=0.04, disaster_stop=0.06,
        )
        engine._check_liquidation_distance()
        self.assertEqual(engine.closed_with, [])


if __name__ == "__main__":
    unittest.main()

