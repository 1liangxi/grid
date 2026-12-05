from __future__ import annotations

from unittest.mock import patch

from analysis.db import BINANCE_KLINE_URLS, fetch_klines_binance


class FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> list:
        return []


def test_perp_fetch_uses_futures_endpoint() -> None:
    with patch("analysis.db.requests.get", return_value=FakeResponse()) as request:
        fetch_klines_binance("perp", "BTCUSDT", "15m", 0, 1)
    assert request.call_args.args[0] == BINANCE_KLINE_URLS["perp"]


def test_spot_fetch_uses_spot_endpoint() -> None:
    with patch("analysis.db.requests.get", return_value=FakeResponse()) as request:
        fetch_klines_binance("spot", "BTCUSDT", "15m", 0, 1)
    assert request.call_args.args[0] == BINANCE_KLINE_URLS["spot"]
