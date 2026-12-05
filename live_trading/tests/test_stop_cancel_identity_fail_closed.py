from __future__ import annotations

from types import SimpleNamespace

from live_trading.engine import LiveEngine


class _NoopCancelClient:
    def __init__(self) -> None:
        self.cancel_calls = 0

    def cancel_order(self, symbol_id: int, order: dict) -> None:
        self.cancel_calls += 1
        # Simulate an acknowledged/returned cancel path whose exchange state
        # still shows the same order. Confirmation, not the request return, is
        # the safety boundary.


class _OrderIdOnlyExecution:
    def __init__(self) -> None:
        self.client = _NoopCancelClient()
        self.states = {"BTC": SimpleNamespace(client=self.client, symbol_id=1)}
        self.orders = [{"orderID": "stop-1", "side": 2, "modifier": 2}]

    @staticmethod
    def _order_identity(order: dict):
        value = order.get("orderID")
        return ("orderID", str(value)) if value is not None else None

    def get_open_orders_for(self, coin: str) -> list[dict]:
        return [dict(order) for order in self.orders]


class _UnidentifiableExecution(_OrderIdOnlyExecution):
    def __init__(self) -> None:
        super().__init__()
        self.orders = [{"side": 2, "modifier": 2}]

    @staticmethod
    def _order_identity(order: dict):
        return None


def _engine(execution) -> LiveEngine:
    engine = LiveEngine.__new__(LiveEngine)
    engine.execution = execution
    engine.logger = SimpleNamespace(event=lambda *args, **kwargs: None)
    return engine


def test_stop_cancel_fallback_does_not_vacuously_confirm_order_id_only_target() -> None:
    execution = _OrderIdOnlyExecution()
    engine = _engine(execution)

    assert engine._cancel_and_confirm_stop_orders("BTC", execution.orders) is False
    assert execution.client.cancel_calls == 1


def test_stop_cancel_fails_closed_when_nonempty_target_has_no_confirmable_identity() -> None:
    execution = _UnidentifiableExecution()
    engine = _engine(execution)

    assert engine._cancel_and_confirm_stop_orders("BTC", execution.orders) is False
    assert execution.client.cancel_calls == 1
