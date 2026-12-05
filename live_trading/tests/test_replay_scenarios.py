from __future__ import annotations

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from live_trading.replay_scenarios import (
    apply_grid_counterfactuals,
    apply_only_strategy_leg,
    apply_shadow_v1_eth_hold_gate,
    normalize_disabled_grids,
    normalize_only_strategy_leg,
    normalize_preempt_blocked_grids,
    scenario_slug,
    STRATEGY_LEGS,
)


class ReplayScenarioTests(unittest.TestCase):
    def _engine(self, *, trend_active: bool = False):
        return SimpleNamespace(
            trend_leg=object() if trend_active else None,
            grid_signal_cache={
                "BTC": {"deploy": True, "scheduled_utc": "2026-01-01T00:00:00+00:00"},
                "ETH": {"deploy": True, "scheduled_utc": "2026-01-01T00:00:00+00:00"},
                "SOL": {"deploy": False},
            },
        )

    def _shadow_engine(self, *, btc_deploy: bool = False, sol_deploy: bool = False):
        trend = SimpleNamespace(
            coin="BTC",
            side="BUY",
            entry=100.0,
            stop=95.0,
        )
        return SimpleNamespace(
            trend_leg=trend,
            grid_leg=None,
            grid_signal_cache={
                "BTC": {"deploy": btc_deploy},
                "ETH": {
                    "deploy": True,
                    "scheduled_utc": "2026-01-01T00:00:00+00:00",
                },
                "SOL": {"deploy": sol_deploy},
            },
            trend_signal_cache={"BTC": {"atr": 1.0}},
            execution=SimpleNamespace(
                clients={
                    "BTC": SimpleNamespace(
                        get_ticker=Mock(return_value={"mid": 100.0})
                    )
                }
            ),
        )

    def test_disable_grid_filters_only_selected_coin(self) -> None:
        engine = self._engine()
        events = apply_grid_counterfactuals(
            engine,
            disabled_grids=["eth"],
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertTrue(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertEqual(engine.grid_signal_cache["ETH"]["reason"], "replay_grid_disabled")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "counterfactual_grid_disabled")
        self.assertEqual(events[0]["coin"], "ETH")

    def test_no_preempt_invalidates_grid_when_trend_owns_pool(self) -> None:
        engine = self._engine(trend_active=True)
        events = apply_grid_counterfactuals(
            engine,
            no_grid_preempt_trend=True,
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertFalse(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertEqual(engine.grid_signal_cache["BTC"]["reason"], "replay_grid_preempt_blocked")
        self.assertEqual(len(events), 2)
        self.assertTrue(all(e["type"] == "counterfactual_grid_preempt_blocked" for e in events))

    def test_selective_no_preempt_blocks_only_listed_grid(self) -> None:
        engine = self._engine(trend_active=True)
        events = apply_grid_counterfactuals(
            engine,
            no_grid_preempt_trend_for=["ETH"],
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertTrue(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertEqual(engine.grid_signal_cache["ETH"]["reason"], "replay_grid_preempt_blocked")
        self.assertEqual([event["coin"] for event in events], ["ETH"])

    def test_global_no_preempt_supersedes_selective_list(self) -> None:
        engine = self._engine(trend_active=True)
        events = apply_grid_counterfactuals(
            engine,
            no_grid_preempt_trend=True,
            no_grid_preempt_trend_for=["ETH"],
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertFalse(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertEqual([event["coin"] for event in events], ["BTC", "ETH"])

    def test_no_preempt_does_nothing_when_pool_is_free(self) -> None:
        engine = self._engine(trend_active=False)
        events = apply_grid_counterfactuals(
            engine,
            no_grid_preempt_trend=True,
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertTrue(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertTrue(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertEqual(events, [])

    def test_shadow_gate_does_nothing_without_active_trend(self) -> None:
        engine = self._engine()
        engine.grid_leg = None
        events = apply_shadow_v1_eth_hold_gate(
            engine,
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(events, [])
        self.assertTrue(engine.grid_signal_cache["ETH"]["deploy"])

    def test_shadow_gate_skips_eth_when_btc_is_first_candidate(self) -> None:
        engine = self._shadow_engine(btc_deploy=True, sol_deploy=True)
        with patch("live_trading.replay_scenarios.shadow_preemption_decision") as decision:
            events = apply_shadow_v1_eth_hold_gate(
                engine,
                now=datetime(2026, 1, 1, tzinfo=timezone.utc),
            )
        self.assertEqual(events, [])
        decision.assert_not_called()
        self.assertTrue(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertTrue(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertTrue(engine.grid_signal_cache["SOL"]["deploy"])

    def test_shadow_gate_hold_suppresses_eth_and_later_same_decision_grids(self) -> None:
        engine = self._shadow_engine(sol_deploy=True)
        decision = {
            "score_version": "weakest_normalized_margin_v1",
            "hysteresis": 0.10,
            "candidate_score": 0.2,
            "candidate_components": {"range_margin": 0.2},
            "trend_score": 0.8,
            "trend_components": {"stop_buffer": 0.8},
            "score_delta": -0.6,
            "recommendation": "hold",
        }
        with patch(
            "live_trading.replay_scenarios.shadow_preemption_decision",
            return_value=decision,
        ) as shadow_decision:
            events = apply_shadow_v1_eth_hold_gate(
                engine,
                now=datetime(2026, 1, 1, tzinfo=timezone.utc),
            )
        shadow_decision.assert_called_once()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "counterfactual_shadow_v1_eth_hold_gate")
        self.assertEqual(events[0]["action"], "HOLD_INCUMBENT")
        self.assertEqual(events[0]["suppressed_grid_coins"], ["ETH", "SOL"])
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertFalse(engine.grid_signal_cache["SOL"]["deploy"])
        self.assertEqual(
            engine.grid_signal_cache["ETH"]["reason"],
            "replay_shadow_v1_eth_hold",
        )
        self.assertEqual(engine.trend_leg.coin, "BTC")

    @patch("live_trading.replay_scenarios.shadow_preemption_decision")
    def test_shadow_gate_passthrough_recommendations_do_not_mutate(self, decision) -> None:
        for recommendation in ("switch", "indeterminate", "observe_only"):
            with self.subTest(recommendation=recommendation):
                engine = self._shadow_engine(sol_deploy=True)
                decision.return_value = {
                    "score_version": "weakest_normalized_margin_v1",
                    "hysteresis": 0.10,
                    "candidate_score": 0.5,
                    "candidate_components": {},
                    "trend_score": 0.5,
                    "trend_components": {},
                    "score_delta": 0.0,
                    "recommendation": recommendation,
                }
                events = apply_shadow_v1_eth_hold_gate(
                    engine,
                    now=datetime(2026, 1, 1, tzinfo=timezone.utc),
                )
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["action"], "PRODUCTION_PASSTHROUGH")
                self.assertEqual(events[0]["suppressed_grid_coins"], [])
                self.assertTrue(engine.grid_signal_cache["ETH"]["deploy"])
                self.assertTrue(engine.grid_signal_cache["SOL"]["deploy"])

    def test_scenario_identity_is_stable(self) -> None:
        self.assertEqual(normalize_disabled_grids(["ETH", "btc", "ETH"]), ("BTC", "ETH"))
        self.assertEqual(normalize_preempt_blocked_grids(["eth", "BTC", "eth"]), ("BTC", "ETH"))
        self.assertEqual(
            scenario_slug(disabled_grids=["ETH"], no_grid_preempt_trend=True),
            "__grid-off-eth__no-grid-preempt-trend",
        )
        self.assertEqual(
            scenario_slug(no_grid_preempt_trend_for=["ETH"]),
            "__no-grid-preempt-trend-for-eth",
        )
        self.assertEqual(
            scenario_slug(shadow_v1_eth_hold_gate=True),
            "__shadow-v1-eth-hold-gate",
        )
        self.assertEqual(
            scenario_slug(
                no_grid_preempt_trend_for=["ETH"],
                shadow_v1_eth_hold_gate=True,
            ),
            "__no-grid-preempt-trend-for-eth__shadow-v1-eth-hold-gate",
        )
        self.assertEqual(scenario_slug(), "")

    def test_all_only_strategy_leg_values_are_supported(self) -> None:
        self.assertEqual(
            [normalize_only_strategy_leg(value) for value in STRATEGY_LEGS],
            list(STRATEGY_LEGS),
        )
        self.assertIsNone(normalize_only_strategy_leg(None))

    def test_grid_isolation_keeps_only_target_grid_and_disables_trend_entries(self) -> None:
        engine = SimpleNamespace(
            grid_signal_cache={
                coin: {"deploy": True} for coin in ("BTC", "ETH", "SOL")
            },
            trend_signal_cache={
                coin: {"signal": "long", "exit_long": True}
                for coin in ("BTC", "ETH", "SOL")
            },
            trend_leg=None,
        )
        apply_only_strategy_leg(engine, only_strategy_leg="ETH_GRID")
        self.assertTrue(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertFalse(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertFalse(engine.grid_signal_cache["SOL"]["deploy"])
        self.assertEqual(
            {engine.trend_signal_cache[coin]["signal"] for coin in ("BTC", "ETH", "SOL")},
            {"hold"},
        )
        self.assertTrue(engine.trend_signal_cache["ETH"]["exit_long"])

    def test_trend_isolation_keeps_target_exit_semantics_and_disables_all_grids(self) -> None:
        target = {"signal": "hold", "exit_long": True, "exit_donchian_long": 90.0}
        engine = SimpleNamespace(
            grid_signal_cache={
                coin: {"deploy": True} for coin in ("BTC", "ETH", "SOL")
            },
            trend_signal_cache={
                "BTC": {"signal": "long", "exit_long": False},
                "ETH": dict(target),
                "SOL": {"signal": "short", "exit_short": True},
            },
            trend_leg=None,
        )
        apply_only_strategy_leg(engine, only_strategy_leg="ETH_TREND")
        self.assertTrue(all(not signal["deploy"] for signal in engine.grid_signal_cache.values()))
        self.assertEqual(engine.trend_signal_cache["ETH"], target)
        self.assertEqual(engine.trend_signal_cache["BTC"]["signal"], "hold")
        self.assertEqual(engine.trend_signal_cache["SOL"]["signal"], "hold")

    def test_only_strategy_leg_noop_and_slug_are_deterministic(self) -> None:
        engine = SimpleNamespace(
            grid_signal_cache={"BTC": {"deploy": True}},
            trend_signal_cache={"BTC": {"signal": "long"}},
            trend_leg=None,
        )
        before = {
            "grid": dict(engine.grid_signal_cache),
            "trend": dict(engine.trend_signal_cache),
        }
        apply_only_strategy_leg(engine, only_strategy_leg=None)
        self.assertEqual(engine.grid_signal_cache, before["grid"])
        self.assertEqual(engine.trend_signal_cache, before["trend"])
        self.assertEqual(
            scenario_slug(only_strategy_leg="BTC_GRID"),
            "__only-strategy-leg-btc-grid",
        )

    def test_mixed_only_strategy_leg_flags_are_rejected(self) -> None:
        from live_trading import replay_engine

        with patch(
            "sys.argv",
            [
                "replay_engine",
                "--only-strategy-leg",
                "BTC_GRID",
                "--disable-grid",
                "ETH",
            ],
        ):
            with self.assertRaises(SystemExit):
                replay_engine.main()


if __name__ == "__main__":
    unittest.main()
