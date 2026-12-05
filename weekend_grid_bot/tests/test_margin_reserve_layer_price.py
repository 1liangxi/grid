from __future__ import annotations

from types import SimpleNamespace

from weekend_grid_bot.bot import WeekendGridBot


def make_bot(**cfg_overrides) -> WeekendGridBot:
    values = {
        "grid_notional": 300.0,
        "leverage": 3,
        "grid_levels": 20,
        "margin_reserve_levels": 2,
    }
    values.update(cfg_overrides)
    bot = WeekendGridBot.__new__(WeekendGridBot)
    bot.cfg = SimpleNamespace(**values)
    return bot


def test_margin_reserve_uses_highest_session_layer_price() -> None:
    bot = make_bot()
    # 300U / 20 levels / 100U anchor => 0.15 base units per level.
    # At the 120U upper layer the real per-level margin is 120 * 0.15 / 3 = 6U.
    bot.state = {"size_base": 0.15, "levels": [80.0, 100.0, 120.0]}

    assert abs(bot._margin_reserve() - 12.0) < 1e-12


def test_margin_reserve_falls_back_for_legacy_state_without_session_pricing() -> None:
    bot = make_bot()
    bot.state = {}

    assert abs(bot._margin_reserve() - 2 * (300.0 / 3 / 20)) < 1e-12


def test_margin_reserve_zero_levels_setting_stays_zero() -> None:
    bot = make_bot(margin_reserve_levels=0)
    bot.state = {"size_base": 0.15, "levels": [80.0, 100.0, 120.0]}

    assert bot._margin_reserve() == 0.0


def test_margin_reserve_ignores_invalid_session_prices_and_uses_valid_max() -> None:
    bot = make_bot()
    bot.state = {"size_base": 0.15, "levels": [0.0, -1.0, 110.0]}

    assert abs(bot._margin_reserve() - 11.0) < 1e-12
