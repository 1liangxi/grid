from __future__ import annotations

import pandas as pd

from live_trading.historical_data import HistoricalDataProvider, SYMBOLS_BY_COIN


def _provider_without_database() -> HistoricalDataProvider:
    provider = HistoricalDataProvider.__new__(HistoricalDataProvider)
    provider.klines = {
        coin: {
            "1h": pd.DataFrame({"close": [1.0]}),
            "1d": pd.DataFrame({"close": [1.0]}),
        }
        for coin in SYMBOLS_BY_COIN
    }
    provider.funding = {
        "BTC": pd.Series([0.001]),
        "SOL": pd.Series([0.002]),
    }
    provider.dvol = {
        "BTC": pd.Series([50.0]),
        "ETH": pd.Series([60.0]),
    }
    return provider


def test_binance_symbol_round_trip_uses_single_registry() -> None:
    provider = _provider_without_database()

    for coin, (binance_symbol, _sodex_symbol) in SYMBOLS_BY_COIN.items():
        assert provider.coin_for_symbol(binance_symbol) == coin


def test_grid_snapshots_publish_registered_symbols() -> None:
    provider = _provider_without_database()

    for coin, (binance_symbol, sodex_symbol) in SYMBOLS_BY_COIN.items():
        snapshot = provider.minimal_snapshot_for_event("grid", coin)
        assert snapshot[coin]["binance_symbol"] == binance_symbol
        assert snapshot[coin]["sodex_symbol"] == sodex_symbol

    sol_snapshot = provider.minimal_snapshot_for_event("grid", "SOL")
    btc_binance, btc_sodex = SYMBOLS_BY_COIN["BTC"]
    assert sol_snapshot["BTC"]["binance_symbol"] == btc_binance
    assert sol_snapshot["BTC"]["sodex_symbol"] == btc_sodex


def test_trend_snapshots_publish_registered_symbols() -> None:
    provider = _provider_without_database()
    snapshot = provider.minimal_snapshot_for_event("trend", "BTC")

    for coin, (binance_symbol, sodex_symbol) in SYMBOLS_BY_COIN.items():
        assert snapshot[coin]["binance_symbol"] == binance_symbol
        assert snapshot[coin]["sodex_symbol"] == sodex_symbol
