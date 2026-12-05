from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from live_trading.engine import GridLeg, LiveEngine
from weekend_grid_bot.grid import build_absolute_grid, seed_orders
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


class RejectOnceClient:
    def __init__(self, grid) -> None:
        self.open_orders: list[dict] = []
        self.traded: set[str] = set()
        self.sent: list[dict] = []
        self.reject_next = False
        for sequence, seed in enumerate(seed_orders(grid, 100.0, mode="neutral", skip_band=0.25)):
            identity = f"seed-{sequence}"
            self.open_orders.append(
                {
                    "orderID": f"order-{sequence}",
                    "clOrdID": identity,
                    "side": seed.side,
                    "price": seed.price,
                    "size": 1.0,
                    "reduce_only": seed.reduce_only,
                }
            )

    def get_ticker(self):
        return {"mid": 100.0}

    def recent_trade_clord_ids(self, _limit):
        return set(self.traded)

    def cancel_order(self, _symbol_id, order):
        identity = str(order.get("clOrdID") or order.get("orderID") or "")
        self.open_orders = [
            existing
            for existing in self.open_orders
            if identity not in {
                str(existing.get("clOrdID") or ""),
                str(existing.get("orderID") or ""),
            }
        ]

    def place_orders(self, _symbol_id, orders):
        if self.reject_next:
            self.reject_next = False
            raise RuntimeError("explicit reject")
        for raw in orders:
            identity = f"replacement-{len(self.sent) + 1}"
            raw["clOrdID"] = identity
            normalized = {
                "orderID": f"replacement-order-{len(self.sent) + 1}",
                "clOrdID": identity,
                "side": int(raw["side"]),
                "price": float(raw["price"]),
                "size": float(raw["quantity"]),
                "reduce_only": bool(raw.get("reduceOnly", False)),
            }
            self.sent.append(dict(normalized))
            self.open_orders.append(dict(normalized))
        return {"orders": []}


class FakeExecution:
    def __init__(self, client) -> None:
        self.client = client
        self.states = {
            "BTC": SimpleNamespace(
                client=client,
                symbol_id=1,
                symbol_info={"tickSize": 0.01},
            )
        }

    def get_open_orders_for(self, _coin):
        return [dict(order) for order in self.client.open_orders]

    @staticmethod
    def get_positions():
        return {"BTC": {"quantity": 0.0}}


def _engine_10_levels() -> tuple[LiveEngine, RejectOnceClient]:
    grid = build_absolute_grid(95.0, 105.0, 10, tick=0.01)
    client = RejectOnceClient(grid)
    engine = LiveEngine.__new__(LiveEngine)
    engine.execution = FakeExecution(client)
    engine.dry_run = False
    engine.persist_state = False
    prev_active = {
        str(order["clOrdID"]): {
            "level_index": min(
                range(len(grid.levels)),
                key=lambda idx: abs(grid.levels[idx] - float(order["price"])),
            ),
            "side": int(order["side"]),
            "price": float(order["price"]),
            "size": float(order["size"]),
        }
        for order in client.open_orders
    }
    engine.grid_leg = GridLeg(
        coin="BTC",
        anchor=100.0,
        width=0.10,
        levels=10,
        notional=1000.0,
        started_at=datetime.now(timezone.utc),
        scheduled_end_at=datetime.now(timezone.utc) + timedelta(days=7),
        grid=grid,
        size_base=1.0,
        prev_active=prev_active,
        seeded=True,
    )
    return engine, client


def _fill_adjacent_buys(engine: LiveEngine, client: RejectOnceClient) -> int:
    leg = engine.grid_leg
    assert leg is not None
    filled = {
        int(info["level_index"]): identity
        for identity, info in leg.prev_active.items()
        if int(info["side"]) == SIDE_BUY and int(info["level_index"]) in {3, 4}
    }
    assert set(filled) == {3, 4}
    filled_ids = set(filled.values())
    client.open_orders = [
        order for order in client.open_orders if order["clOrdID"] not in filled_ids
    ]
    client.traded.update(filled_ids)
    return 4


def test_definite_rejection_preserves_replacement_until_success() -> None:
    engine, client = _engine_10_levels()
    leg = engine.grid_leg
    assert leg is not None

    target_level = _fill_adjacent_buys(engine, client)
    client.reject_next = True

    with pytest.raises(RuntimeError, match="explicit reject"):
        engine._reconcile_grid()

    markers = [
        info for info in leg.prev_active.values()
        if info.get("_replacement_pending")
    ]
    assert len(markers) == 1
    assert int(markers[0]["_target_level_index"]) == target_level
    assert markers[0]["side"] == SIDE_SELL
    assert client.sent == []

    # The next tick must retry the missing replacement instead of forgetting it.
    engine._reconcile_grid()
    assert len(client.sent) == 1
    assert client.sent[0]["side"] == SIDE_SELL
    assert abs(client.sent[0]["price"] - leg.grid.levels[target_level]) < 1e-9

    # Once the replacement is visible, the durable marker is consumed and a
    # further tick must not manufacture another identity for the same fill.
    engine._reconcile_grid()
    assert len(client.sent) == 1
    assert not any(
        info.get("_replacement_pending") for info in leg.prev_active.values()
    )


def test_sent_replacement_filled_before_next_snapshot_does_not_retry_same_rung() -> None:
    engine, client = _engine_10_levels()
    leg = engine.grid_leg
    assert leg is not None

    target_level = _fill_adjacent_buys(engine, client)
    engine._reconcile_grid()
    assert len(client.sent) == 1
    first_replacement = dict(client.sent[0])
    assert first_replacement["side"] == SIDE_SELL
    assert abs(first_replacement["price"] - leg.grid.levels[target_level]) < 1e-9
    assert any(info.get("_replacement_pending") for info in leg.prev_active.values())

    # Accepted replacement disappears before any later open-order snapshot, but
    # its exact clOrdID is already terminally visible in trades.
    client.open_orders = [
        order
        for order in client.open_orders
        if order["clOrdID"] != first_replacement["clOrdID"]
    ]
    client.traded.add(first_replacement["clOrdID"])

    engine._reconcile_grid()

    # The filled SELL may legitimately create the lower-rung BUY, but the old
    # marker must not resurrect another SELL at the already-completed rung.
    later = client.sent[1:]
    assert later
    assert any(order["side"] == SIDE_BUY for order in later)
    assert not any(
        order["side"] == SIDE_SELL
        and abs(order["price"] - leg.grid.levels[target_level]) < 1e-9
        for order in later
    )
    assert not any(
        info.get("_replacement_pending")
        and int(info["_target_level_index"]) == target_level
        and info["side"] == SIDE_SELL
        for info in leg.prev_active.values()
    )


def test_ambiguous_pending_still_blocks_replacement_retry() -> None:
    engine, _client = _engine_10_levels()
    leg = engine.grid_leg
    assert leg is not None
    marker = {
        "_replacement_pending": True,
        "_target_level_index": 4,
        "level_index": None,
        "side": SIDE_SELL,
        "price": leg.grid.levels[4],
        "size": 1.0,
        "reduce_only": False,
    }
    leg.prev_active = {"replace-pending:2:4": marker}
    ambiguous = {
        "orderID": None,
        "clOrdID": "livegrid-BTC-unknown",
        "side": SIDE_BUY,
        "price": leg.grid.levels[2],
        "size": 1.0,
        "_ambiguous_pending": True,
    }
    result = __import__("weekend_grid_bot.grid", fromlist=["plan"]).plan(
        open_orders=[ambiguous],
        prev_active=leg.prev_active,
        grid=leg.grid,
        mid=100.0,
        anchor=100.0,
        size_base=1.0,
        mode="neutral",
        skip_band=0.25,
        seeded=True,
        max_writes=8,
        max_open_orders=80,
        traded=set(),
        lost_keys=set(),
    )
    assert result["intents"] == []
    assert result["next_active"] == leg.prev_active