from __future__ import annotations

import unittest

from live_trading.replay_engine import _canonicalize_replay_open_orders
from live_trading.mock_execution import MockClient
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


class ReplayOrderIdentityTests(unittest.TestCase):
    def test_replay_report_normalizes_only_volatile_stop_suffixes(self) -> None:
        orders = {
            "BTC": [
                {
                    "clOrdID": "wkg-sl-BTC-1788064376710-9e3272",
                    "orderID": "btc-stop",
                    "side": 2,
                    "price": 100.0,
                    "stop_price": 99.0,
                }
            ],
            "SOL": [
                {
                    "clOrdID": "livegrid-SOL-19",
                    "orderID": "sol-grid",
                    "side": 1,
                    "price": 19.0,
                }
            ],
        }
        normalized = _canonicalize_replay_open_orders(orders)
        self.assertEqual(normalized["BTC"][0]["clOrdID"], "wkg-sl-BTC")
        self.assertEqual(normalized["SOL"][0]["clOrdID"], "livegrid-SOL-19")
        self.assertEqual(normalized["BTC"][0]["orderID"], "btc-stop")
        self.assertEqual(normalized["BTC"][0]["stop_price"], 99.0)

    def test_replay_report_keeps_duplicate_canonicalized_stops(self) -> None:
        orders = {
            "BTC": [
                {"clOrdID": "wkg-sl-BTC-1-a", "orderID": "first", "size": 1.0},
                {"clOrdID": "wkg-sl-BTC-2-b", "orderID": "second", "size": 2.0},
            ]
        }
        normalized = _canonicalize_replay_open_orders(orders)
        self.assertEqual(len(normalized["BTC"]), len(orders["BTC"]))
        self.assertEqual(
            [row["clOrdID"] for row in normalized["BTC"]],
            ["wkg-sl-BTC", "wkg-sl-BTC"],
        )
        self.assertEqual(
            [row["orderID"] for row in normalized["BTC"]],
            ["first", "second"],
        )

    def test_wall_clock_grid_ids_are_normalized_to_unique_sequence(self) -> None:
        client = MockClient("BTC", 1)
        orders = [
            {
                "clOrdID": "livegrid-BTC-1777777777777-0",
                "side": SIDE_BUY,
                "price": 99,
                "quantity": 1,
            },
            {
                "clOrdID": "livegrid-BTC-1777777777777-0",
                "side": SIDE_SELL,
                "price": 101,
                "quantity": 1,
            },
        ]
        result = client.place_orders(1, orders)
        ids = [row["clOrdID"] for row in result["orders"]]
        self.assertEqual(ids, ["livegrid-BTC-1", "livegrid-BTC-2"])
        self.assertEqual(len(set(ids)), 2)

    def test_same_order_sequence_is_reproducible_across_runs(self) -> None:
        def run_once() -> list[str]:
            client = MockClient("ETH", 2)
            client.place_orders(
                2,
                [
                    {
                        "clOrdID": "livegrid-ETH-111-0",
                        "side": SIDE_BUY,
                        "price": 99,
                        "quantity": 1,
                    },
                    {
                        "clOrdID": "wkg-sl-999999999",
                        "side": SIDE_SELL,
                        "price": 0,
                        "quantity": 1,
                    },
                ],
            )
            return [str(row["clOrdID"]) for row in client.open_orders]

        self.assertEqual(run_once(), run_once())
        self.assertEqual(run_once(), ["livegrid-ETH-1", "wkg-sl-ETH-2"])

    def test_market_fill_id_is_deterministic(self) -> None:
        client = MockClient("SOL", 3)
        client.current_mid = 100.0
        first = client.place_market_order(symbol_id=3, side=SIDE_BUY, quantity=1.0)
        second = client.place_market_order(symbol_id=3, side=SIDE_SELL, quantity=1.0, reduce_only=True)
        self.assertEqual(first["clOrdID"], "mkt-SOL-1")
        self.assertEqual(second["clOrdID"], "mkt-SOL-2")


if __name__ == "__main__":
    unittest.main()
