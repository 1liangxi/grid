from __future__ import annotations

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from live_trading.engine import LiveEngine
from live_trading.risk_budget import grid_position_budget, trend_position_budget


UTC = timezone.utc


class CaptureLog:
    def __init__(self) -> None:
        self.events: list[tuple[tuple, dict]] = []

    def event(self, *args, **kwargs) -> None:
        self.events.append((args, kwargs))

    def error(self, *args, **kwargs) -> None:
        return None


class TrendRiskBudgetTests(unittest.TestCase):
    def test_low_atr_position_is_capped_by_effective_leverage(self) -> None:
        budget = trend_position_budget(
            equity=400.0,
            entry=100.0,
            atr=0.1,
            risk_pct=0.01,
            stop_atr_mult=2.0,
            max_effective_leverage=2.0,
        )
        self.assertTrue(budget.capped)
        self.assertEqual(budget.cap_reason, "max_effective_leverage")
        self.assertAlmostEqual(budget.notional, 800.0)
        self.assertAlmostEqual(budget.effective_leverage, 2.0)
        self.assertLess(budget.risk_usd, budget.requested_risk_usd)

    def test_normal_atr_position_keeps_risk_sizing(self) -> None:
        budget = trend_position_budget(
            equity=400.0,
            entry=100.0,
            atr=2.0,
            risk_pct=0.01,
            stop_atr_mult=2.0,
            max_effective_leverage=2.0,
        )
        self.assertFalse(budget.capped)
        self.assertAlmostEqual(budget.qty, 1.0)
        self.assertAlmostEqual(budget.notional, 100.0)
        self.assertAlmostEqual(budget.risk_usd, 4.0)

    def test_absolute_notional_cap_can_be_stricter(self) -> None:
        budget = trend_position_budget(
            equity=400.0,
            entry=100.0,
            atr=0.1,
            risk_pct=0.01,
            stop_atr_mult=2.0,
            max_effective_leverage=2.0,
            max_notional_usd=500.0,
        )
        self.assertTrue(budget.capped)
        self.assertEqual(budget.cap_reason, "max_notional_usd")
        self.assertAlmostEqual(budget.notional, 500.0)


class GridRiskBudgetTests(unittest.TestCase):
    def test_frozen_three_x_grid_is_not_capped_by_default(self) -> None:
        budget = grid_position_budget(
            equity=400.0,
            requested_notional=1200.0,
            width=0.06,
            levels=10,
            lock_levels=6,
            disaster_stop=0.06,
        )
        self.assertFalse(budget.capped)
        self.assertAlmostEqual(budget.notional, 1200.0)
        self.assertLess(budget.estimated_stress_loss_pct, 0.20)

    def test_high_leverage_grid_is_capped_by_stress_budget(self) -> None:
        budget = grid_position_budget(
            equity=400.0,
            requested_notional=2800.0,
            width=0.06,
            levels=10,
            lock_levels=6,
            disaster_stop=0.06,
        )
        self.assertTrue(budget.capped)
        self.assertEqual(budget.cap_reason, "max_grid_stress_loss")
        self.assertAlmostEqual(budget.estimated_stress_loss_pct, 0.20)
        self.assertLess(budget.notional, 2800.0)

    def test_grid_without_lockdown_assumes_full_inventory(self) -> None:
        budget = grid_position_budget(
            equity=400.0,
            requested_notional=1200.0,
            width=0.06,
            levels=10,
            lock_levels=0,
            disaster_stop=0.06,
        )
        self.assertAlmostEqual(budget.inventory_fraction, 1.0)
        self.assertTrue(budget.capped)


class EngineRiskBudgetIntegrationTests(unittest.TestCase):
    @staticmethod
    def _base_engine() -> LiveEngine:
        engine = object.__new__(LiveEngine)
        engine._now = lambda: datetime(2026, 8, 28, tzinfo=UTC)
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
        return engine

    def test_start_trend_uses_effective_leverage_cap(self) -> None:
        engine = self._base_engine()
        engine.config = SimpleNamespace(
            raw={
                "trend_leg": {
                    "risk": {"risk_per_trade": 0.01, "stop_atr_mult": 2.0}
                },
                "risk_budget": {"trend_max_effective_leverage": 2.0},
            },
            symbols={"BTC": {}},
        )

        class Client:
            def get_ticker(self):
                return {"last": 100.0}

        class Execution:
            clients = {"BTC": Client()}

            def get_positions(self):
                return {"BTC": None}

            def get_open_orders(self):
                return {"BTC": []}

            def available_margin(self, coin=None):
                return 400.0

        engine.execution = Execution()
        engine._start_trend("BTC", {"signal": "long", "atr": 0.1})
        self.assertIsNotNone(engine.trend_leg)
        self.assertAlmostEqual(engine.trend_leg.qty * engine.trend_leg.entry, 800.0)

    def test_start_grid_uses_stress_budget_cap(self) -> None:
        engine = self._base_engine()
        engine.config = SimpleNamespace(
            # `liquidation_safety_fraction` is relaxed here so this test keeps measuring the STRESS cap
            # it is about: at 7x a 12.36 % stop with 60 % inventory loses 0.54 of the margin, which the
            # liquidation guard refuses by default. The guard has its own tests in
            # `test_liquidation_guard.py`.
            raw={"risk_budget": {"grid_max_stress_loss_pct": 0.20,
                                 "liquidation_safety_fraction": 1.0}},
            symbols={
                "BTC": {
                    "grid": {
                        "levels": 10,
                        "lock_levels": 6,
                        "disaster_stop": 0.06,
                    }
                }
            },
            capital_total_usd=400.0,
            leverage=7,
        )

        class Client:
            def get_ticker(self):
                return {"mid": 100.0}

        engine.execution = SimpleNamespace(
            clients={"BTC": Client()},
            states={"BTC": SimpleNamespace(symbol_info={"tickSize": 1.0})},
            get_positions=lambda: {"BTC": None},
            get_open_orders=lambda: {"BTC": []},
            available_margin=lambda coin=None: 400.0,
        )
        engine._reconcile_grid = lambda initial=False: None
        engine._start_grid("BTC", {"deploy": True, "width": 0.06, "rng72": 0.06})
        self.assertIsNotNone(engine.grid_leg)
        self.assertLess(engine.grid_leg.notional, 2800.0)
        budget = grid_position_budget(
            equity=400.0,
            requested_notional=2800.0,
            width=0.12,
            levels=10,
            lock_levels=6,
            disaster_stop=0.06,
        )
        self.assertAlmostEqual(engine.grid_leg.notional, budget.notional)


if __name__ == "__main__":
    unittest.main()
