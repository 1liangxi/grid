"""F12 of the pre-live audit: a sizing check that could not be made must fail.

The audit's M probe: ten levels, capital 100, `minNotional` 5, `minQuantity`
0.001 and **no price**. The old code turned the quantity requirement into zero
and returned `sufficient: true`, although at 60,000 that same minimum means 600
USDT. Unknown is not a pass.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from live_trading.config import LiveConfig
from live_trading.venue_rules import symbol_rules_report


def config(*, capital: float = 100.0, levels: int = 10) -> LiveConfig:
    return LiveConfig(
        {
            "capital": {"initial_total_usd": capital},
            "leverage": 1,
            "symbols": {
                "BTC": {"sodex_symbol": "BTC-USDT", "grid": {"levels": levels}},
                "ETH": {"sodex_symbol": "ETH-USDT", "grid": {"levels": levels}},
                "SOL": {"sodex_symbol": "SOL-USDT", "grid": {"levels": levels}},
            },
        }
    )


def execution(info: dict) -> SimpleNamespace:
    return SimpleNamespace(
        states={
            coin: SimpleNamespace(symbol_info=dict(info))
            for coin in ("BTC", "ETH", "SOL")
        }
    )


METADATA_WITHOUT_PRICE = {
    "minNotional": "5",
    "minQuantity": "0.001",
    "stepSize": "0.001",
    "tickSize": "0.01",
}


class TestF12SizingUnknown:
    def test_a_quantity_floor_without_a_price_is_not_a_pass(self):
        report = symbol_rules_report(config(), execution(METADATA_WITHOUT_PRICE))
        assert report["sufficient"] is False
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["sufficient"] is False
        assert eth["binding"] == "unverifiable"
        assert any("no reference price" in warning for warning in eth["warnings"])

    def test_the_same_account_passes_once_a_price_is_known_and_clears_it(self):
        """The point is not to fail everything: it is to check what can be checked."""
        report = symbol_rules_report(
            config(capital=100.0),
            execution({**METADATA_WITHOUT_PRICE, "lastTradePrice": "3000"}),
        )
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        # With a price the size floor is evaluable: 0.001 ETH at 3000 is 3 USDT
        # per level (30 for ten), which is *below* the 5 USDT notional floor, so
        # the notional floor binds at 50 USDT and 100 clears it.
        assert eth["binding"] == "min_notional"
        assert eth["required_capital_usd"] == pytest.approx(50.0)
        assert eth["sufficient"] is True
        assert report["sufficient"] is True

    def test_a_ticker_price_rescues_a_metadata_that_has_none(self):
        report = symbol_rules_report(
            config(capital=100.0),
            execution(METADATA_WITHOUT_PRICE),
            reference_prices={"BTC": 60000.0, "ETH": 3000.0, "SOL": 150.0},
        )
        btc = next(coin for coin in report["coins"] if coin["coin"] == "BTC")
        assert btc["sufficient"] is False, "60000 x 0.001 x 10 = 600 USDT"
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["sufficient"] is True

    def test_a_notional_only_venue_needs_no_price(self):
        info = {"minNotional": "5", "stepSize": "0.001", "tickSize": "0.01"}
        report = symbol_rules_report(config(capital=100.0), execution(info))
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["sufficient"] is True
        assert eth["binding"] == "min_notional"

    def test_a_flat_emergency_floor_is_still_reported_without_a_price(self):
        """`marketMinQuantity` is a size floor too, so it cannot be waved through."""
        info = {"minNotional": "5", "marketMinQuantity": "0.01", "tickSize": "0.01"}
        report = symbol_rules_report(config(capital=1000.0), execution(info))
        assert report["sufficient"] is False
