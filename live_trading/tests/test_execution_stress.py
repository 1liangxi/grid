from __future__ import annotations

from types import SimpleNamespace

import pytest

from live_trading.execution_comparison import ComparisonMockExecution
from live_trading.execution_stress import STRESS_PROFILES, StressComparisonMockExecution
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


def _config() -> SimpleNamespace:
    return SimpleNamespace(
        capital_total_usd=400.0,
        raw={"fees": {"maker": 0.0, "taker": 0.0}},
    )


def _execution(profile: str) -> StressComparisonMockExecution:
    return StressComparisonMockExecution(_config(), profile)


def test_market_slippage_is_adverse_for_buy_and_sell() -> None:
    buy_execution = _execution("market_only_severe")
    buy_execution.set_bar("ETH", {"open": 100, "high": 100, "low": 100, "close": 100})
    buy_execution.clients["ETH"].place_market_order(
        symbol_id=1, side=SIDE_BUY, quantity=1.0, cl_ord_id="buy"
    )
    assert buy_execution.clients["ETH"].position["entry_price"] == pytest.approx(100.15)

    sell_execution = _execution("market_only_severe")
    sell_execution.set_bar("ETH", {"open": 100, "high": 100, "low": 100, "close": 100})
    sell_execution.clients["ETH"].place_market_order(
        symbol_id=1, side=SIDE_SELL, quantity=1.0, cl_ord_id="sell"
    )
    assert sell_execution.clients["ETH"].position["entry_price"] == pytest.approx(99.85)


def test_stop_gap_is_bounded_by_bar_extreme_for_both_sides() -> None:
    long_execution = _execution("stop_gap_only_severe")
    long_execution.set_bar("ETH", {"open": 100, "high": 100, "low": 100, "close": 100})
    long_execution.clients["ETH"].place_market_order(
        symbol_id=1, side=SIDE_BUY, quantity=1.0, cl_ord_id="long-entry"
    )
    long_execution.place_stop_loss(
        "ETH", 95.0, quantity=1.0, entry_side=SIDE_BUY, cl_ord_id="long-stop"
    )
    long_execution.set_bar("ETH", {"open": 100, "high": 100, "low": 94, "close": 95})
    assert long_execution.clients["ETH"].fill_trace[-1]["fill_price"] == pytest.approx(94.715)
    assert long_execution.clients["ETH"].position_info(1) is None

    short_execution = _execution("stop_gap_only_severe")
    short_execution.set_bar("ETH", {"open": 100, "high": 100, "low": 100, "close": 100})
    short_execution.clients["ETH"].place_market_order(
        symbol_id=1, side=SIDE_SELL, quantity=1.0, cl_ord_id="short-entry"
    )
    short_execution.place_stop_loss(
        "ETH", 105.0, quantity=1.0, entry_side=SIDE_SELL, cl_ord_id="short-stop"
    )
    short_execution.set_bar("ETH", {"open": 100, "high": 106, "low": 100, "close": 105})
    assert short_execution.clients["ETH"].fill_trace[-1]["fill_price"] == pytest.approx(105.315)
    assert short_execution.clients["ETH"].position_info(1) is None


@pytest.mark.parametrize(
    "profile,first_remaining",
    [("partial_limit_only_severe", 0.5), ("moderate_combined", 0.25)],
)
def test_partial_limit_fill_uses_original_size_per_touched_bar(
    profile: str,
    first_remaining: float,
) -> None:
    execution = _execution(profile)
    client = execution.clients["ETH"]
    execution.set_bar("ETH", {"open": 100, "high": 100, "low": 100, "close": 100})
    client.place_market_order(symbol_id=1, side=SIDE_BUY, quantity=1.0, cl_ord_id="entry")
    client.place_orders(
        1,
        [{
            "clOrdID": "limit",
            "side": SIDE_SELL,
            "type": 1,
            "timeInForce": 1,
            "price": 101,
            "quantity": 1,
            "reduceOnly": True,
        }],
    )
    execution.set_bar("ETH", {"open": 100, "high": 102, "low": 100, "close": 101})
    assert client.position["quantity"] == pytest.approx(first_remaining)
    assert client.open_orders[0]["size"] == pytest.approx(first_remaining)
    execution.set_bar("ETH", {"open": 100, "high": 102, "low": 100, "close": 101})
    assert client.position_info(1) is None
    assert client.open_orders == []


def test_reduce_only_limit_never_flips_position() -> None:
    execution = _execution("market_only_severe")
    client = execution.clients["ETH"]
    execution.set_bar("ETH", {"open": 100, "high": 100, "low": 100, "close": 100})
    client.place_market_order(symbol_id=1, side=SIDE_BUY, quantity=1.0, cl_ord_id="entry")
    client.place_orders(
        1,
        [{
            "clOrdID": "reduce-only",
            "side": SIDE_SELL,
            "type": 1,
            "timeInForce": 1,
            "price": 101,
            "quantity": 2,
            "reduceOnly": True,
        }],
    )
    execution.set_bar("ETH", {"open": 100, "high": 102, "low": 100, "close": 101})
    assert client.position_info(1) is None
    assert client.position["quantity"] >= 0


def test_margin_haircut_only_changes_available_margin() -> None:
    execution = _execution("margin_only_severe")
    assert execution.equity() == pytest.approx(400.0)
    assert execution.available_margin() == pytest.approx(320.0)


def test_none_profile_is_the_existing_comparison_semantics() -> None:
    assert STRESS_PROFILES["none"] == {
        "market_slippage_bps": 0.0,
        "stop_gap_bps": 0.0,
        "limit_fill_fraction": 1.0,
        "margin_haircut": 0.0,
    }
    assert not isinstance(ComparisonMockExecution(_config()), StressComparisonMockExecution)
