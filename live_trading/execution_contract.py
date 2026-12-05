"""Explicit structural contracts for LiveEngine execution backends.

The engine historically accepted several duck-typed execution implementations.
That flexibility is useful for replay, but it also allowed a backend to miss a
lifecycle method until a specific runtime path happened to call it.  This module
makes the supported boundaries machine-checkable without coupling production
execution to a concrete class hierarchy.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .execution_semantics import EntryFill, ProtectiveStopConfirmation


CORE_EXECUTION_METHODS = (
    "connect",
    "available_margin",
    "get_positions",
    "get_open_orders",
    "get_open_orders_for",
    "cancel_all_open_orders",
    "flatten_position",
)

TREND_LIFECYCLE_METHODS = (
    "place_market_entry",
    "reconcile_market_entry",
    "place_stop_loss",
    "confirm_protective_stop",
    "emergency_flatten_known",
)

FULL_EXECUTION_METHODS = CORE_EXECUTION_METHODS + TREND_LIFECYCLE_METHODS


class ExecutionContractError(TypeError):
    """Raised when an execution backend does not satisfy the declared contract."""

    def __init__(self, backend_name: str, missing: tuple[str, ...]) -> None:
        self.backend_name = backend_name
        self.missing = missing
        super().__init__(
            f"execution backend {backend_name} is missing required methods: "
            + ", ".join(missing)
        )


@runtime_checkable
class CoreExecutionBackend(Protocol):
    clients: dict[str, Any]
    states: dict[str, Any]

    def connect(self, set_leverage: bool = False) -> None: ...

    def available_margin(self, coin: str | None = None) -> float | None: ...

    def get_positions(self) -> dict[str, dict[str, Any] | None]: ...

    def get_open_orders(self) -> dict[str, list[dict[str, Any]]]: ...

    def get_open_orders_for(self, coin: str) -> list[dict[str, Any]]: ...

    def cancel_all_open_orders(self, coin: str) -> int: ...

    def flatten_position(self, coin: str) -> bool: ...


@runtime_checkable
class TrendLifecycleExecutionBackend(CoreExecutionBackend, Protocol):
    def place_market_entry(
        self,
        coin: str,
        entry_side: int,
        requested_quantity: float,
        cl_ord_id: str,
    ) -> EntryFill | None: ...

    def reconcile_market_entry(
        self,
        coin: str,
        entry_side: int,
        cl_ord_id: str,
        **kwargs: Any,
    ) -> EntryFill | None: ...

    def place_stop_loss(
        self,
        coin: str,
        stop_price: float,
        quantity: float | None = None,
        *,
        entry_side: int | None = None,
        cl_ord_id: str | None = None,
    ) -> dict[str, Any]: ...

    def confirm_protective_stop(
        self,
        coin: str,
        cl_ord_id: str,
        **kwargs: Any,
    ) -> ProtectiveStopConfirmation: ...

    def emergency_flatten_known(
        self,
        coin: str,
        entry_side: int,
        quantity: float,
    ) -> bool: ...


def missing_execution_methods(
    backend: object,
    *,
    require_trend_lifecycle: bool = True,
) -> tuple[str, ...]:
    """Return missing callable members for a backend instance or class."""

    required = (
        FULL_EXECUTION_METHODS
        if require_trend_lifecycle
        else CORE_EXECUTION_METHODS
    )
    return tuple(
        name for name in required
        if not callable(getattr(backend, name, None))
    )


def require_execution_contract(
    backend: object,
    *,
    require_trend_lifecycle: bool = True,
) -> object:
    """Fail fast with a stable diagnostic when a backend contract is incomplete."""

    missing = missing_execution_methods(
        backend,
        require_trend_lifecycle=require_trend_lifecycle,
    )
    if missing:
        backend_name = getattr(backend, "__name__", type(backend).__name__)
        raise ExecutionContractError(str(backend_name), missing)
    return backend
