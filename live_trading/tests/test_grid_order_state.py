from __future__ import annotations

import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from live_trading.engine import GridLeg, LiveEngine
from live_trading.execution import ExecutionState, SodexExecutionLayer
from weekend_grid_bot.grid import build_absolute_grid, plan
from weekend_grid_bot.sodex_client import AmbiguousWriteError, SIDE_BUY, SIDE_SELL


class GridPlannerStateTests(unittest.TestCase):
    def test_partial_initial_seed_is_completed_on_next_visible_tick(self) -> None:
        grid = build_absolute_grid(95.0, 105.0, 10, tick=0.01)
        first = plan(
            open_orders=[],
            prev_active={},
            grid=grid,
            mid=100.0,
            anchor=100.0,
            size_base=1.0,
            mode="neutral",
            seeded=False,
            max_writes=8,
            traded=set(),
            lost_keys=set(),
        )
        first_places = [i for i in first["intents"] if i.kind == "place"]
        self.assertEqual(len(first_places), 8)

        visible = [
            {
                "orderID": f"order-{n}",
                "clOrdID": f"seed-{n}",
                "side": intent.order["side"],
                "price": intent.order["price"],
                "size": intent.order["size"],
            }
            for n, intent in enumerate(first_places)
        ]
        second = plan(
            open_orders=visible,
            prev_active={},
            grid=grid,
            mid=100.0,
            anchor=100.0,
            size_base=1.0,
            mode="neutral",
            seeded=True,
            max_writes=8,
            traded=set(),
            lost_keys=set(),
        )
        second_places = [i for i in second["intents"] if i.kind == "place"]
        self.assertEqual(len(second_places), 2)
        occupied = {int(i.order["level_index"]) for i in first_places + second_places}
        self.assertEqual(len(occupied), 10)

    def test_delayed_trade_keeps_identity_then_generates_replacement(self) -> None:
        grid = build_absolute_grid(99.0, 103.0, 5, tick=1.0)
        previous = {
            "grid-old-1": {
                "level_index": 1,
                "side": SIDE_BUY,
                "price": 100.0,
                "size": 1.0,
            }
        }
        missing = plan(
            open_orders=[],
            prev_active=previous,
            grid=grid,
            mid=101.0,
            anchor=101.0,
            size_base=1.0,
            mode="neutral",
            seeded=True,
            max_writes=8,
            traded=set(),
            lost_keys=set(),
        )
        self.assertEqual(missing["intents"], [])
        self.assertIn("grid-old-1", missing["next_active"])

        confirmed = plan(
            open_orders=[],
            prev_active=missing["next_active"],
            grid=grid,
            mid=101.0,
            anchor=101.0,
            size_base=1.0,
            mode="neutral",
            seeded=True,
            max_writes=8,
            traded={"grid-old-1"},
            lost_keys=set(),
        )
        places = [i for i in confirmed["intents"] if i.kind == "place"]
        self.assertEqual(len(places), 1)
        self.assertEqual(places[0].order["side"], SIDE_SELL)
        self.assertEqual(places[0].order["level_index"], 2)

    def test_ambiguous_placeholder_freezes_all_grid_mutations(self) -> None:
        grid = build_absolute_grid(99.0, 103.0, 5, tick=1.0)
        previous = {
            "known": {
                "level_index": 1,
                "side": SIDE_BUY,
                "price": 100.0,
                "size": 1.0,
            }
        }
        result = plan(
            open_orders=[
                {
                    "clOrdID": "livegrid-BTC-unknown",
                    "side": SIDE_SELL,
                    "price": 102.0,
                    "size": 1.0,
                    "_ambiguous_pending": True,
                }
            ],
            prev_active=previous,
            grid=grid,
            mid=101.0,
            anchor=101.0,
            size_base=1.0,
            mode="neutral",
            seeded=True,
            max_writes=8,
            traded=set(),
            lost_keys=set(),
        )
        self.assertEqual(result["intents"], [])
        self.assertEqual(result["next_active"], previous)
        self.assertEqual(result["fills"], [])


class PendingGridWriteJournalTests(unittest.TestCase):
    def _layer(self, journal: Path) -> SodexExecutionLayer:
        layer = SodexExecutionLayer.__new__(SodexExecutionLayer)
        layer._client_order_seq = 0
        layer._client_order_lock = threading.Lock()
        layer._pending_grid_lock = threading.RLock()
        layer._pending_grid_journal_path = str(journal)
        layer._pending_grid_writes = {}
        layer._pending_grid_loaded = False
        layer._pending_grid_recovery_error = None
        layer.states = {}
        return layer

    def test_ambiguous_write_persists_final_identity_before_returning_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            layer = self._layer(journal)

            def ambiguous(_symbol_id, _orders):
                raise AmbiguousWriteError("ack lost")

            wrapped = layer._wrap_client_place_orders("BTC", ambiguous)
            with patch("live_trading.execution.time.time", return_value=1234.5):
                with self.assertRaises(AmbiguousWriteError):
                    wrapped(
                        1,
                        [
                            {
                                "clOrdID": "livegrid-BTC-engine-placeholder",
                                "side": SIDE_BUY,
                                "price": "100",
                                "quantity": "1",
                                "reduceOnly": False,
                            }
                        ],
                    )

            payload = json.loads(journal.read_text(encoding="utf-8"))
            self.assertEqual(list(payload), ["livegrid-BTC-1234500-1"])
            self.assertEqual(
                payload["livegrid-BTC-1234500-1"]["order"]["clOrdID"],
                "livegrid-BTC-1234500-1",
            )

    def test_pending_identity_survives_layer_recreation_and_is_exposed_as_placeholder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            first = self._layer(journal)
            first._remember_pending_grid_writes(
                "ETH",
                [
                    {
                        "clOrdID": "livegrid-ETH-1-1",
                        "side": SIDE_SELL,
                        "price": "102",
                        "quantity": "2",
                        "reduceOnly": False,
                    }
                ],
            )

            second = self._layer(journal)

            class Client:
                @staticmethod
                def get_open_orders():
                    return []

                @staticmethod
                def _unwrap_list(payload):
                    return payload

                @staticmethod
                def normalize_order(order):
                    return dict(order)

            client = Client()
            second.states["ETH"] = ExecutionState(
                symbol="ETH",
                client=client,
                symbol_id=2,
                symbol_info={},
            )
            orders = second.get_open_orders_for("ETH")
            self.assertEqual(len(orders), 1)
            self.assertEqual(orders[0]["clOrdID"], "livegrid-ETH-1-1")
            self.assertTrue(orders[0]["_ambiguous_pending"])

    def test_confirmed_success_removes_journal_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            layer = self._layer(journal)

            def accepted(_symbol_id, orders):
                return {"orders": orders}

            wrapped = layer._wrap_client_place_orders("SOL", accepted)
            wrapped(
                3,
                [
                    {
                        "clOrdID": "livegrid-SOL-engine-placeholder",
                        "side": SIDE_BUY,
                        "price": "20",
                        "quantity": "3",
                        "reduceOnly": False,
                    }
                ],
            )
            payload = json.loads(journal.read_text(encoding="utf-8"))
            self.assertEqual(payload, {})

    def test_corrupt_existing_journal_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            journal.write_text("{not-json", encoding="utf-8")
            layer = self._layer(journal)

            class Client:
                @staticmethod
                def get_open_orders():
                    return []

                @staticmethod
                def _unwrap_list(payload):
                    return payload

                @staticmethod
                def normalize_order(order):
                    return dict(order)

            layer.states["BTC"] = ExecutionState(
                symbol="BTC", client=Client(), symbol_id=1, symbol_info={}
            )
            with self.assertRaises(RuntimeError):
                layer.get_open_orders_for("BTC")
            self.assertTrue(layer._pending_grid_loaded)
            self.assertIsNotNone(layer._pending_grid_recovery_error)
            self.assertTrue(layer.grid_writes_blocked("BTC"))

    def test_missing_journal_is_valid_empty_startup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            layer = self._layer(journal)
            layer._ensure_pending_grid_state()
            self.assertEqual(layer._pending_grid_writes, {})
            self.assertIsNone(layer._pending_grid_recovery_error)
            self.assertFalse(layer.grid_writes_blocked("BTC"))

    def test_invalid_record_fails_closed_instead_of_being_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            journal.write_text(
                json.dumps({"bad-id": {"coin": "BTC", "order": {"side": SIDE_BUY}}}),
                encoding="utf-8",
            )
            layer = self._layer(journal)
            layer._ensure_pending_grid_state()
            self.assertTrue(layer.grid_writes_blocked("BTC"))
            self.assertIsNotNone(layer._pending_grid_recovery_error)

    def test_engine_does_not_restore_frozen_order_while_ambiguous_write_pending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            layer = self._layer(journal)
            layer._remember_pending_grid_writes(
                "BTC",
                [{
                    "clOrdID": "livegrid-BTC-pending-1",
                    "side": SIDE_SELL,
                    "price": "102",
                    "quantity": "1",
                    "reduceOnly": False,
                }],
            )
            writes: list[list[dict]] = []

            class Client:
                @staticmethod
                def get_open_orders():
                    return []

                @staticmethod
                def _unwrap_list(payload):
                    return payload

                @staticmethod
                def normalize_order(order):
                    return dict(order)

                @staticmethod
                def recent_trade_clord_ids(_limit=100):
                    return set()

                @staticmethod
                def get_ticker():
                    return {"mid": 101.0}

                @staticmethod
                def position_info(_symbol_id):
                    return {"quantity": 0.0}

                @staticmethod
                def cancel_order(_symbol_id, _order):
                    return None

                @staticmethod
                def place_orders(_symbol_id, orders):
                    writes.append([dict(order) for order in orders])
                    return {"orders": orders}

            client = Client()
            client.place_orders = layer._wrap_client_place_orders("BTC", client.place_orders)
            layer.states["BTC"] = ExecutionState(
                symbol="BTC", client=client, symbol_id=1, symbol_info={"tickSize": 1.0}
            )
            layer.clients = {"BTC": client}

            grid = build_absolute_grid(99.0, 103.0, 5, tick=1.0)
            engine = LiveEngine.__new__(LiveEngine)
            engine.execution = layer
            engine.dry_run = False
            engine.grid_leg = GridLeg(
                coin="BTC",
                anchor=101.0,
                width=4 / 101.0,
                levels=5,
                notional=500.0,
                started_at=datetime.now(timezone.utc),
                scheduled_end_at=datetime.now(timezone.utc) + timedelta(days=1),
                grid=grid,
                size_base=1.0,
                prev_active={},
                seeded=True,
                lock_levels=2,
                frozen_orders={
                    "1:0": {
                        "level_index": 0,
                        "side": SIDE_BUY,
                        "price": 99.0,
                        "size": 1.0,
                    }
                },
            )

            engine._reconcile_grid()

            self.assertEqual(writes, [])
            self.assertIn("1:0", engine.grid_leg.frozen_orders)


if __name__ == "__main__":
    unittest.main()
