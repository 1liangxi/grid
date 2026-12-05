from __future__ import annotations

import unittest
from types import SimpleNamespace

from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL

from live_trading.shadow_allocator import (
    DEFAULT_SHADOW_SWITCH_HYSTERESIS,
    grid_admission_score,
    shadow_preemption_decision,
    trend_continuation_score,
)


class ShadowAllocatorTests(unittest.TestCase):
    def test_btc_grid_score_uses_weakest_gate_margin(self) -> None:
        score = grid_admission_score(
            "BTC",
            {"deploy": True, "rng72": 0.0417, "pw_er": 0.2186},
        )
        self.assertTrue(score.valid)
        self.assertAlmostEqual(score.components["range_margin"], 0.78, places=6)
        self.assertAlmostEqual(score.components["er_margin"], (0.45 - 0.2186) / 0.45, places=6)
        self.assertAlmostEqual(score.value or -1, score.components["er_margin"], places=6)

    def test_eth_grid_score_is_limited_by_weakest_margin(self) -> None:
        score = grid_admission_score(
            "ETH",
            {
                "deploy": True,
                "n_cross_q": 0.9615,
                "ch_slope_q": 0.2885,
                "pos10": 0.2151,
                "rng72": 0.038819919488781815,
            },
        )
        self.assertTrue(score.valid)
        self.assertAlmostEqual(score.components["slope_margin"], 0.27875, places=6)
        self.assertAlmostEqual(score.value or -1, 0.27875, places=6)

    def test_non_deployable_grid_is_not_scored(self) -> None:
        score = grid_admission_score("BTC", {"deploy": False})
        self.assertFalse(score.valid)
        self.assertIsNone(score.value)
        self.assertEqual(score.reason, "grid_not_deployable")

    def test_long_trend_score_uses_weaker_exit_or_stop_buffer(self) -> None:
        leg = SimpleNamespace(coin="BTC", side=SIDE_BUY, entry=100.0, stop=90.0)
        score = trend_continuation_score(
            leg,
            {"atr": 5.0, "exit_long": False, "exit_donchian_long": 96.0},
            price=102.0,
        )
        self.assertTrue(score.valid)
        self.assertAlmostEqual(score.components["exit_buffer"], 1.0, places=6)
        self.assertAlmostEqual(score.components["stop_buffer"], 1.0, places=6)
        self.assertAlmostEqual(score.value or -1, 1.0, places=6)

    def test_short_trend_exit_due_scores_zero(self) -> None:
        leg = SimpleNamespace(coin="ETH", side=SIDE_SELL, entry=100.0, stop=110.0)
        score = trend_continuation_score(
            leg,
            {"atr": 5.0, "exit_short": True, "exit_donchian_short": 95.0},
            price=96.0,
        )
        self.assertTrue(score.valid)
        self.assertEqual(score.value, 0.0)
        self.assertEqual(score.reason, "trend_exit_due")

    def test_shadow_decision_has_fixed_hysteresis_band(self) -> None:
        leg = SimpleNamespace(coin="ETH", side=SIDE_SELL, entry=100.0, stop=110.0)
        result = shadow_preemption_decision(
            active_trend=leg,
            trend_signal={"atr": 10.0, "exit_short": False, "exit_donchian_short": 105.0},
            trend_price=100.0,
            candidate_coin="BTC",
            candidate_signal={"deploy": True, "rng72": 0.045, "pw_er": 0.10},
        )
        self.assertEqual(result["hysteresis"], DEFAULT_SHADOW_SWITCH_HYSTERESIS)
        self.assertIn(result["recommendation"], {"switch", "hold", "indeterminate"})
        self.assertIsNotNone(result["score_delta"])


if __name__ == "__main__":
    unittest.main()
