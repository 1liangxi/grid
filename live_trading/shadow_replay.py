"""Audit actual trend-to-grid switches without changing deterministic replay output."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pandas as pd

from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL

from .config import LiveConfig
from .historical_data import HistoricalDataProvider
from .shadow_allocator import (
    DEFAULT_SHADOW_SWITCH_HYSTERESIS,
    SCORE_VERSION,
    shadow_preemption_decision,
)
from .signals import trend_signals

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _utc(value: Any) -> datetime:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts.to_pydatetime()


def extract_actual_preemptions(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Pair actual grid-priority trend exits with the grid that immediately followed."""
    active_trend: dict[str, Any] | None = None
    pending_stop: dict[str, Any] | None = None
    out: list[dict[str, Any]] = []

    for event in report.get("events", []):
        kind = event.get("type")
        if kind == "trend_start":
            active_trend = event
            pending_stop = None
            continue
        if kind == "trend_stop":
            if event.get("reason") == "grid_signal_priority" and active_trend is not None:
                pending_stop = {"trend_start": active_trend, "trend_stop": event}
            else:
                pending_stop = None
            active_trend = None
            continue
        if kind == "grid_start" and pending_stop is not None:
            if str(event.get("time")) == str(pending_stop["trend_stop"].get("time")):
                out.append({**pending_stop, "grid_start": event})
            pending_stop = None
    return out


def _grid_outcome(report: dict[str, Any], coin: str, start_time: str) -> dict[str, Any] | None:
    for leg in report.get("attribution", {}).get("legs", []):
        if (
            leg.get("strategy") == f"{coin}_grid"
            and str(leg.get("start")) == str(start_time)
        ):
            return {
                "end": leg.get("end"),
                "reason": leg.get("reason"),
                "contribution_usd": leg.get("contribution_usd"),
                "return_on_initial_pct": leg.get("return_on_initial_pct"),
            }
    return None


def build_shadow_audit(
    report: dict[str, Any],
    *,
    cfg: Any,
    hist: HistoricalDataProvider,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    stop_mult = float(cfg.raw["trend_leg"]["risk"]["stop_atr_mult"])

    for pair in extract_actual_preemptions(report):
        trend_start = pair["trend_start"]
        trend_stop = pair["trend_stop"]
        grid_start = pair["grid_start"]
        trend_coin = str(trend_start["coin"])
        candidate_coin = str(grid_start["coin"])
        start_time = _utc(trend_start["time"])
        decision_time = _utc(grid_start["time"])

        start_bar = hist.risk_bar(trend_coin, start_time)
        decision_bar = hist.risk_bar(trend_coin, decision_time)
        entry_signal = trend_start.get("signal", {})
        atr_at_entry = float(entry_signal.get("atr") or 0.0)
        side_name = str(entry_signal.get("signal") or "")
        if start_bar is None or decision_bar is None or atr_at_entry <= 0 or side_name not in {"long", "short"}:
            rows.append(
                {
                    "time": grid_start.get("time"),
                    "candidate_coin": candidate_coin,
                    "active_trend_coin": trend_coin,
                    "recommendation": "observe_only",
                    "reason": "unable_to_reconstruct_active_trend",
                }
            )
            continue

        entry = float(start_bar["close"])
        side = SIDE_BUY if side_name == "long" else SIDE_SELL
        stop = entry - (1 if side_name == "long" else -1) * stop_mult * atr_at_entry
        leg = SimpleNamespace(
            coin=trend_coin,
            side=side,
            entry=entry,
            stop=stop,
        )

        snap = hist.minimal_snapshot_for_event("trend", "ALL")
        snap["decision_time"] = decision_time
        current_trend_signal = trend_signals(snap).get(trend_coin, {})
        decision = shadow_preemption_decision(
            active_trend=leg,
            trend_signal=current_trend_signal,
            trend_price=float(decision_bar["close"]),
            candidate_coin=candidate_coin,
            candidate_signal=dict(grid_start.get("signal") or {}),
        )
        rows.append(
            {
                "time": grid_start.get("time"),
                "actual_action": "switch",
                "actual_trend_stop_reason": trend_stop.get("reason"),
                "trend_started_at": trend_start.get("time"),
                "trend_entry_reconstructed": entry,
                "trend_stop_reconstructed": stop,
                "trend_price_at_decision": float(decision_bar["close"]),
                "candidate_scheduled_utc": (grid_start.get("signal") or {}).get("scheduled_utc"),
                "candidate_actual_outcome": _grid_outcome(report, candidate_coin, str(grid_start.get("time"))),
                **decision,
            }
        )

    return {
        "score_version": SCORE_VERSION,
        "hysteresis": DEFAULT_SHADOW_SWITCH_HYSTERESIS,
        "semantics": (
            "diagnostic only: weakest normalized margins from already-causal signals; "
            "does not alter FCFS execution and is not an expected-return model"
        ),
        "actual_preemptions": len(rows),
        "recommendations": {
            name: sum(row.get("recommendation") == name for row in rows)
            for name in ("switch", "hold", "indeterminate", "observe_only")
        },
        "decisions": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--report",
        default=os.path.join(ROOT, "output", "live_engine_replay_report.json"),
        help="deterministic baseline replay JSON to audit",
    )
    parser.add_argument(
        "--output",
        default=os.path.join(ROOT, "output", "shadow_allocator_report.json"),
    )
    args = parser.parse_args()

    with open(args.report, "r", encoding="utf-8") as f:
        report = json.load(f)
    start = _utc(report["start"])
    end = _utc(report["end"])
    cfg = LiveConfig.load()
    hist = HistoricalDataProvider(start, end)
    audit = build_shadow_audit(report, cfg=cfg, hist=hist)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2, default=str)
    print(json.dumps(audit, ensure_ascii=False, indent=2, default=str))
    print(f"report={args.output}")


if __name__ == "__main__":
    main()
