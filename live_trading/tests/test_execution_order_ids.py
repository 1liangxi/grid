from __future__ import annotations

import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from live_trading.execution import PENDING_GRID_WRITES_PATH, SodexExecutionLayer


class LiveGridClientOrderIdTests(unittest.TestCase):
    def _layer(self) -> SodexExecutionLayer:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        layer = SodexExecutionLayer.__new__(SodexExecutionLayer)
        layer._client_order_seq = 0
        layer._client_order_lock = threading.Lock()
        layer._pending_grid_journal_path = os.path.join(
            temp_dir.name,
            "pending_grid_writes.json",
        )
        self.assertNotEqual(
            os.path.abspath(layer._pending_grid_journal_path),
            os.path.abspath(PENDING_GRID_WRITES_PATH),
        )
        return layer

    def test_same_millisecond_ids_remain_unique(self) -> None:
        layer = self._layer()
        with patch("live_trading.execution.time.time", return_value=1234.5):
            first = layer._next_livegrid_clord_id("BTC")
            second = layer._next_livegrid_clord_id("BTC")
        self.assertNotEqual(first, second)
        self.assertEqual(first, "livegrid-BTC-1234500-1")
        self.assertEqual(second, "livegrid-BTC-1234500-2")

    def test_send_boundary_rewrites_duplicate_engine_ids(self) -> None:
        layer = self._layer()
        captured: list[list[dict]] = []

        def raw_place_orders(symbol_id, orders):
            captured.append([dict(order) for order in orders])
            return {"orders": orders}

        wrapped = layer._wrap_client_place_orders("ETH", raw_place_orders)
        duplicate = "livegrid-ETH-1234500-0"
        with patch("live_trading.execution.time.time", return_value=1234.5):
            wrapped(
                2,
                [
                    {"clOrdID": duplicate, "price": "100"},
                    {"clOrdID": duplicate, "price": "101"},
                ],
            )

        sent = captured[0]
        self.assertEqual(len(sent), 2)
        self.assertNotEqual(sent[0]["clOrdID"], sent[1]["clOrdID"])
        self.assertEqual(sent[0]["clOrdID"], "livegrid-ETH-1234500-1")
        self.assertEqual(sent[1]["clOrdID"], "livegrid-ETH-1234500-2")

    def test_non_grid_client_ids_are_preserved(self) -> None:
        layer = self._layer()
        captured: list[list[dict]] = []

        def raw_place_orders(symbol_id, orders):
            captured.append([dict(order) for order in orders])
            return {"orders": orders}

        wrapped = layer._wrap_client_place_orders("BTC", raw_place_orders)
        wrapped(
            1,
            [
                {"clOrdID": "wkg-sl-explicit", "price": "100"},
                {"clOrdID": "manual-order-1", "price": "101"},
            ],
        )

        self.assertEqual(
            [order["clOrdID"] for order in captured[0]],
            ["wkg-sl-explicit", "manual-order-1"],
        )


if __name__ == "__main__":
    unittest.main()
