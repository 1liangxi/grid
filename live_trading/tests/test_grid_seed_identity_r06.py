from __future__ import annotations

import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from live_trading.engine import GridLeg, LiveEngine
from live_trading.execution import SodexExecutionLayer
from live_trading.state import load_state, save_state
from weekend_grid_bot.grid import build_absolute_grid
from weekend_grid_bot.sodex_client import AmbiguousWriteError, SIDE_BUY, SIDE_SELL


class FinalIdentityExposureTests(unittest.TestCase):
    def test_wrapper_exposes_final_identity_before_ambiguous_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "pending.json"
            layer = SodexExecutionLayer.__new__(SodexExecutionLayer)
            layer._client_order_seq = 0
            layer._client_order_lock = threading.Lock()
            layer._pending_grid_lock = threading.RLock()
            layer._pending_grid_journal_path = str(journal)
            layer._pending_grid_writes = {}
            layer._pending_grid_loaded = True
            layer._pending_grid_recovery_error = None

            def ambiguous(_symbol_id, _orders):
                raise AmbiguousWriteError("ack lost")

            wrapped = layer._wrap_client_place_orders("BTC", ambiguous)
            payload = {
                "clOrdID": "livegrid-BTC-engine-placeholder",
                "side": SIDE_BUY,
                "price": "100",
                "quantity": "1",
                "reduceOnly": False,
            }
            with patch("live_trading.execution.time.time", return_value=1234.5):
                with self.assertRaises(AmbiguousWriteError):
                    wrapped(1, [payload])

            self.assertEqual(payload["clOrdID"], "livegrid-BTC-1234500-1")
            journal_payload = json.loads(journal.read_text(encoding="utf-8"))
            self.assertEqual(list(journal_payload), ["livegrid-BTC-1234500-1"])
            self.assertEqual(
                journal_payload["livegrid-BTC-1234500-1"]["order"]["clOrdID"],
                payload["clOrdID"],
            )


class LiveGridInitialSeedIdentityTests(unittest.TestCase):
    class Client:
        def __init__(self) -> None:
            self.open_orders: list[dict] = []
            self.sent: list[dict] = []
            self.traded: set[str] = set()

        def get_ticker(self):
            return {"mid": 100.0}

        def recent_trade_clord_ids(self, _limit):
            return set(self.traded)

        def cancel_order(self, _symbol_id, order):
            identity = str(order.get("clOrdID") or order.get("orderID") or "")
            self.open_orders = [
                existing
                for existing in self.open_orders
                if identity
                not in {
                    str(existing.get("clOrdID") or ""),
                    str(existing.get("orderID") or ""),
                }
            ]

        def place_orders(self, _symbol_id, orders):
            for raw in orders:
                identity = f"livegrid-BTC-final-{len(self.sent) + 1}"
                raw["clOrdID"] = identity
                normalized = {
                    "orderID": f"order-{len(self.sent) + 1}",
                    "clOrdID": identity,
                    "side": int(raw["side"]),
                    "price": float(raw["price"]),
                    "size": float(raw["quantity"]),
                    "reduce_only": bool(raw.get("reduceOnly", False)),
                }
                self.sent.append(dict(normalized))
                self.open_orders.append(dict(normalized))
            return {"orders": []}

    class Execution:
        def __init__(self, client) -> None:
            self.states = {
                "BTC": SimpleNamespace(
                    client=client,
                    symbol_id=1,
                    symbol_info={"tickSize": 0.01},
                )
            }
            self.client = client

        def get_open_orders_for(self, _coin):
            return [dict(order) for order in self.client.open_orders]

        @staticmethod
        def get_positions():
            return {"BTC": {"quantity": 0.0}}

    def _engine(self):
        client = self.Client()
        engine = LiveEngine.__new__(LiveEngine)
        engine.execution = self.Execution(client)
        engine.dry_run = False
        engine.persist_state = False
        grid = build_absolute_grid(95.0, 105.0, 20, tick=0.01)
        engine.grid_leg = GridLeg(
            coin="BTC",
            anchor=100.0,
            width=0.10,
            levels=20,
            notional=2000.0,
            started_at=datetime.now(timezone.utc),
            scheduled_end_at=datetime.now(timezone.utc) + timedelta(days=7),
            grid=grid,
            size_base=1.0,
        )
        return engine, client

    def test_sent_seed_identity_survives_fill_before_next_tick(self) -> None:
        engine, client = self._engine()
        engine._reconcile_grid(initial=True)

        leg = engine.grid_leg
        assert leg is not None
        self.assertEqual(len(client.sent), 8)
        self.assertEqual(
            set(leg.prev_active), {order["clOrdID"] for order in client.sent}
        )
        self.assertFalse(leg.seeded)
        self.assertEqual(len(leg.seed_pending_levels), 12)

        filled_identity = client.sent[-1]["clOrdID"]
        filled_level = int(leg.prev_active[filled_identity]["level_index"])
        client.open_orders = [
            order
            for order in client.open_orders
            if order["clOrdID"] != filled_identity
        ]
        client.traded.add(filled_identity)

        engine._reconcile_grid()
        self.assertNotIn(filled_identity, leg.prev_active)
        replacement = [
            info
            for info in leg.prev_active.values()
            if info.get("level_index") is not None
            and int(info["level_index"]) == filled_level + 1
        ]
        self.assertEqual(len(replacement), 1)
        self.assertEqual(replacement[0]["side"], SIDE_SELL)
        self.assertFalse(leg.seeded)

        engine._reconcile_grid()
        self.assertTrue(leg.seeded)
        self.assertEqual(leg.seed_pending_levels, [])
        self.assertEqual(len(client.sent), 20)

    def test_pending_seed_budget_round_trips_through_state(self) -> None:
        engine, _client = self._engine()
        assert engine.grid_leg is not None
        engine.grid_leg.seed_pending_levels = [8, 9, 10]
        engine.grid_leg.seeded = False
        engine.trend_leg = None
        engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
        engine.trend_signal_cache = {}
        engine.last_trend_stop_utc = {}
        engine.last_grid_stop = {}
        engine.pending_decisions = {}
        engine.last_eval_utc = datetime.now(timezone.utc)
        engine.last_monitor = {}
        engine.account_safety_latched = False
        engine.account_safety_reason = ""
        engine.pending_trend_entry = None

        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "state.json")
            save_state(engine, path)
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(
                payload["grid_leg"]["seed_pending_levels"], [8, 9, 10]
            )

            restored = LiveEngine.__new__(LiveEngine)
            restored.execution = engine.execution
            restored.grid_leg = None
            restored.trend_leg = None
            restored.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
            restored.trend_signal_cache = {}
            restored.last_trend_stop_utc = {}
            restored.last_grid_stop = {}
            restored.pending_decisions = {}
            restored.last_eval_utc = datetime.now(timezone.utc)
            restored.last_monitor = {}
            restored.account_safety_latched = False
            restored.account_safety_reason = ""
            restored.pending_trend_entry = None
            load_state(restored, path)
            assert restored.grid_leg is not None
            self.assertEqual(
                restored.grid_leg.seed_pending_levels, [8, 9, 10]
            )
            self.assertFalse(restored.grid_leg.seeded)


if __name__ == "__main__":
    unittest.main()
