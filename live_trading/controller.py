"""Live controller: data guard -> signal engine -> SODEX execution."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

from .config import LiveConfig
from .data_guard import LiveDataGuard
from .execution import SodexExecutionLayer
from .execution_contract import require_execution_contract
from .signals import evaluate_signals


log = logging.getLogger("live_trading.controller")


class LiveController:
    def __init__(self, config: LiveConfig, dry_run: bool | None = None):
        self.config = config
        self.dry_run = config.dry_run if dry_run is None else dry_run
        self.guard = LiveDataGuard(config.raw)
        self.execution = SodexExecutionLayer(config)
        # Production startup must fail before connecting to the exchange if the
        # concrete backend has drifted away from LiveEngine's lifecycle contract.
        require_execution_contract(self.execution)

    def status(self) -> dict:
        if not self.execution.states:
            self.execution.connect(set_leverage=False)
        snap = self.guard.snapshot()
        signals = evaluate_signals(snap)
        positions = self.execution.get_positions()
        open_orders = self.execution.get_open_orders()
        return {
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            "data_status": snap.get("data_status"),
            "signals": signals,
            "positions": positions,
            "open_order_count": {k: len(v) for k, v in open_orders.items()},
            "dry_run": self.dry_run,
        }

    def run_once(self) -> dict:
        result = self.status()
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return result

    def loop(self, tick_seconds: int | None = None) -> None:
        tick_seconds = tick_seconds or int(self.config.raw["runtime"].get("tick_ms", 15000) / 1000)
        log.info("live controller loop start dry_run=%s", self.dry_run)
        while True:
            try:
                self.run_once()
            except Exception as exc:  # noqa: BLE001
                log.exception("controller tick failed: %s", exc)
            time.sleep(tick_seconds)

    def flatten(self) -> dict:
        self.execution.connect()
        return self.execution.flatten_all()
