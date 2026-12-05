"""Session state persistence (atomic write: tmp + os.replace)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def default_state() -> dict[str, Any]:
    return {
        "session_key": "",
        "session_start_ms": 0,
        "session_end_ms": 0,
        "anchor_mid": 0.0,
        "lower": 0,
        "upper": 0,
        "levels": [],
        "size_base": 0.0,
        "seeded": False,
        "active": {},
        "suspect": {},
        "frozen_orders": {},
        "fill_missing": None,
        "completed_rungs": 0,
        "grid_profit": 0.0,
        "fees_estimate": 0.0,
        "funding_estimate": 0.0,
        "stopped": False,
        "stop_reason": "",
        "retry_queue": [],
        "deploy_alert_ms": 0,
        "deployed_at_ms": 0,
        "last_tick_ms": 0,
        "session_start_pnl_base": None,
        # range_weekly strategy state
        "weekly_decision": "",      # deploy / skip_detector / skip_cooldown / skip_distance / idle
        "weekly_rng72": None,
        "weekly_er24": None,
        "weekly_week_start": "",
        "cooldown_until_ms": 0,
        "stop_week_close": None,
        "prev_week_close": None,
    }


class StateStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return default_state()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            merged = default_state()
            merged.update(data)
            return merged
        except (json.JSONDecodeError, OSError):
            return default_state()

    def save(self, state: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
