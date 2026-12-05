"""Research-only helpers for frozen standalone strategy-leg audits."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import mean, median
from typing import Any

from tools.replay_provenance import canonical_json_bytes, sha256_file, write_canonical_json


STRATEGY_LEGS = (
    "BTC_GRID",
    "ETH_GRID",
    "SOL_GRID",
    "BTC_TREND",
    "ETH_TREND",
    "SOL_TREND",
)
WINDOWS = (
    {"window": "w0", "start": "2023-01-01", "end": "2023-05-01"},
    {"window": "w1", "start": "2023-05-01", "end": "2023-08-29"},
    {"window": "w2", "start": "2023-08-29", "end": "2023-12-27"},
    {"window": "w3", "start": "2023-12-27", "end": "2024-04-25"},
    {"window": "w4", "start": "2024-04-25", "end": "2024-08-23"},
    {"window": "w5", "start": "2024-08-23", "end": "2024-12-21"},
    {"window": "w6", "start": "2024-12-21", "end": "2025-04-20"},
    {"window": "w7", "start": "2025-04-20", "end": "2025-08-18"},
    {"window": "w8", "start": "2025-08-18", "end": "2025-12-16"},
    {"window": "discovery_2026", "start": "2026-01-01", "end": "2026-08-16"},
)
ONLY_STRATEGY_LEGS = STRATEGY_LEGS


def strategy_name(only_strategy_leg: str) -> str:
    normalized = str(only_strategy_leg).upper()
    if normalized not in STRATEGY_LEGS:
        raise ValueError(f"unsupported strategy leg: {only_strategy_leg}")
    coin, kind = normalized.split("_", 1)
    return f"{coin}_{kind.lower()}"


def build_edge_audit_plan(
    *,
    repo_sha: str,
    tree_sha: str,
    config_sha256: str,
    market_db_sha256: str,
    market_db_size_bytes: int,
    dependency_lock_sha256: str,
) -> dict[str, Any]:
    plan: dict[str, Any] = {
        "schema_version": "1.0",
        "research_context": "STRATEGY_EDGE_AUDIT_DEVELOPMENT_REUSE",
        "repo_sha": repo_sha,
        "tree_identity": tree_sha,
        "config_sha256": config_sha256,
        "market_db_sha256": market_db_sha256,
        "market_db_size_bytes": market_db_size_bytes,
        "dependency_lock_sha256": dependency_lock_sha256,
        "execution_profile": "legacy_mock_compatible",
        "execution_stress_profile": "none",
        "windows": [dict(window) for window in WINDOWS],
        "strategy_legs": list(STRATEGY_LEGS),
        "only_strategy_leg_semantics": {
            "grid": "target grid only; all other grid admission and all trend entries disabled",
            "trend": "target trend only; all grid admission and other trend entries disabled",
            "causal_signals": "calculated before isolation",
            "target_exit_semantics": "unchanged",
        },
        "oos_claim": False,
        "strategy_parameters_frozen": True,
        "production_change": False,
    }
    plan["edge_audit_plan_identity"] = hashlib.sha256(canonical_json_bytes(plan)).hexdigest()
    return plan


def _read_trace(trace: Mapping[str, Any] | str | Path) -> Mapping[str, Any]:
    if isinstance(trace, Mapping):
        return trace
    value = json.loads(Path(trace).read_text(encoding="utf-8"))
    if not isinstance(value, Mapping):
        raise ValueError("model usage trace must be an object")
    return value


def verify_model_bundle(
    trace: Mapping[str, Any] | str | Path,
    *,
    model_root: str | Path,
) -> list[dict[str, Any]]:
    usage = _read_trace(trace)
    records = usage.get("records")
    if not isinstance(records, list):
        raise ValueError("model usage records must be a list")
    root = Path(model_root).resolve()
    entries: dict[str, dict[str, Any]] = {}
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise ValueError(f"model usage record {index} must be an object")
        logical_raw = record.get("model_path")
        if logical_raw is None:
            continue
        if not isinstance(logical_raw, str) or not logical_raw or Path(logical_raw).is_absolute():
            raise ValueError("model usage model_path must be relative")
        logical = Path(logical_raw).as_posix()
        source = (root / Path(logical_raw)).resolve()
        if not source.is_relative_to(root):
            raise ValueError(f"model path escapes model root: {logical}")
        if not source.is_file():
            raise ValueError(f"model file is missing: {logical}")
        as_of = record.get("as_of")
        sha256 = record.get("sha256")
        size_bytes = record.get("size_bytes")
        if not isinstance(as_of, str) or not as_of:
            raise ValueError(f"model as_of missing: {logical}")
        if not isinstance(sha256, str) or not sha256:
            raise ValueError(f"model sha256 missing: {logical}")
        if not isinstance(size_bytes, int) or size_bytes < 0:
            raise ValueError(f"model size_bytes invalid: {logical}")
        actual_sha256 = sha256_file(source)
        actual_size = source.stat().st_size
        if sha256 != actual_sha256 or size_bytes != actual_size:
            raise ValueError(f"model SHA-256/size mismatch: {logical}")
        entry = {
            "logical_path": logical,
            "as_of": as_of,
            "sha256": actual_sha256,
            "size_bytes": actual_size,
        }
        if logical in entries and entries[logical] != entry:
            raise ValueError(f"model trace metadata inconsistent: {logical}")
        entries[logical] = entry
    return [entries[key] for key in sorted(entries)]


def copy_verified_model_bundle(
    trace: Mapping[str, Any] | str | Path,
    *,
    source_root: str | Path,
    destination_root: str | Path,
    reuse_path: str | Path,
) -> list[dict[str, Any]]:
    source = Path(source_root).resolve()
    destination = Path(destination_root).resolve()
    if source == destination:
        raise ValueError("source and destination model roots must be distinct")
    entries = verify_model_bundle(trace, model_root=source)
    destination.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        logical = Path(entry["logical_path"])
        source_path = (source / logical).resolve()
        destination_path = (destination / logical).resolve()
        if not destination_path.is_relative_to(destination):
            raise ValueError("destination model path escapes model root")
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, destination_path)
        if sha256_file(destination_path) != entry["sha256"] or destination_path.stat().st_size != entry["size_bytes"]:
            raise ValueError(f"copied model SHA-256/size mismatch: {entry['logical_path']}")
    evidence = {
        "schema_version": "1.0",
        "mode": "WINDOW_LOCAL_VERIFIED_REUSE",
        "baseline_model_usage_sha256": sha256_file(Path(trace)) if not isinstance(trace, Mapping) else hashlib.sha256(canonical_json_bytes(trace)).hexdigest(),
        "source_root": str(source),
        "destination_root": str(destination),
        "entries": entries,
    }
    write_canonical_json(reuse_path, evidence)
    return entries


def summarize_standalone_report(report: Mapping[str, Any], *, only_strategy_leg: str) -> dict[str, Any]:
    target = strategy_name(only_strategy_leg)
    if report.get("errors") != 0:
        raise ValueError("standalone report contains errors")
    if only_strategy_leg.endswith("_TREND") and report.get("lifecycle_violations") != 0:
        raise ValueError("standalone trend report contains lifecycle violations")
    events = report.get("events")
    if not isinstance(events, list):
        raise ValueError("standalone report events must be a list")
    starts = [event for event in events if event.get("type") in {"grid_start", "trend_start"}]
    non_target_starts = [
        event for event in starts
        if f"{str(event.get('coin')).upper()}_{'grid' if event.get('type') == 'grid_start' else 'trend'}" != target
    ]
    if non_target_starts:
        raise ValueError(f"non-target strategy started in {only_strategy_leg}")
    attribution = report.get("attribution") or {}
    reconciliation_error = attribution.get("reconciliation_error_usd")
    if not isinstance(reconciliation_error, (int, float)) or abs(reconciliation_error) > 0.0001:
        raise ValueError("attribution reconciliation is missing or outside tolerance")
    by_strategy = attribution.get("by_strategy") or {}
    if not isinstance(by_strategy, Mapping):
        raise ValueError("attribution.by_strategy must be an object")
    if set(by_strategy) - {target}:
        raise ValueError(f"non-target strategy contribution in {only_strategy_leg}")
    all_legs = attribution.get("legs") or []
    if not isinstance(all_legs, list) or any(leg.get("strategy") != target for leg in all_legs):
        raise ValueError(f"non-target strategy episode in {only_strategy_leg}")
    legs = list(all_legs)
    if len(starts) != len(legs):
        raise ValueError(f"trend/grid start count does not match episodes in {only_strategy_leg}")
    contributions = [float(leg.get("contribution_usd") or 0.0) for leg in legs]
    positive = [value for value in contributions if value > 0]
    negative = [value for value in contributions if value < 0]
    zero = [value for value in contributions if value == 0]
    total_abs = sum(abs(value) for value in contributions)
    performance = report.get("performance") or {}
    return {
        "activity_status": "OBSERVED" if legs else "NO_ACTIVITY",
        "only_strategy_leg": only_strategy_leg,
        "strategy_name": target,
        "initial_equity": performance.get("initial_equity"),
        "final_equity": performance.get("final_equity"),
        "return_pct": performance.get("return_pct"),
        "max_drawdown_pct": performance.get("max_drawdown_pct"),
        "realized_pnl": performance.get("realized_pnl"),
        "fills": performance.get("fills"),
        "turnover": performance.get("turnover"),
        "fees": performance.get("fees"),
        "funding": performance.get("funding"),
        "episodes": len(contributions),
        "episode_contributions": contributions,
        "positive_episodes": len(positive),
        "negative_episodes": len(negative),
        "zero_episodes": len(zero),
        "open_at_window_end_episodes": sum(bool(leg.get("open")) for leg in legs),
        "total_episode_contribution": sum(contributions),
        "median_episode_contribution": median(contributions) if contributions else None,
        "best_episode": max(contributions) if contributions else None,
        "worst_episode": min(contributions) if contributions else None,
        "top1_absolute_contribution_share": max((abs(value) for value in contributions), default=0.0) / total_abs if total_abs else 0.0,
        "stop_end_reason_counts": dict(Counter(str(leg.get("reason") or "unknown") for leg in legs)),
        "strategy_start_count": len(starts),
        "attribution_reconciliation_error_usd": reconciliation_error,
    }


def aggregate_leg_summaries(summaries: Sequence[Mapping[str, Any]], *, only_strategy_leg: str) -> dict[str, Any]:
    if len(summaries) != len(WINDOWS):
        raise ValueError(f"expected {len(WINDOWS)} window summaries")
    returns = [float(item["return_pct"] or 0.0) for item in summaries]
    drawdowns = [float(item["max_drawdown_pct"] or 0.0) for item in summaries]
    episodes = [
        float(value)
        for item in summaries
        for value in item.get("episode_contributions", [])
    ]
    activity = [item for item in summaries if item["activity_status"] == "OBSERVED"]
    total_abs = sum(abs(value) for value in episodes)
    return {
        "only_strategy_leg": only_strategy_leg,
        "activity_status": "OBSERVED" if activity else "NO_ACTIVITY",
        "activity_windows": len(activity),
        "windows_with_activity": [item.get("window") for item in activity],
        "profitable_windows": sum(value > 0 for value in returns),
        "losing_windows": sum(value < 0 for value in returns),
        "flat_windows": sum(value == 0 for value in returns),
        "total_episodes": sum(int(item["episodes"]) for item in summaries),
        "positive_episodes": sum(int(item["positive_episodes"]) for item in summaries),
        "negative_episodes": sum(int(item["negative_episodes"]) for item in summaries),
        "zero_episodes": sum(int(item["zero_episodes"]) for item in summaries),
        "open_at_window_end_episodes": sum(int(item["open_at_window_end_episodes"]) for item in summaries),
        "mean_window_return_pct": mean(returns) if returns else None,
        "median_window_return_pct": median(returns) if returns else None,
        "min_window_return_pct": min(returns) if returns else None,
        "max_window_return_pct": max(returns) if returns else None,
        "mean_max_drawdown_pct": mean(drawdowns) if drawdowns else None,
        "total_fills": sum(int(item["fills"] or 0) for item in summaries),
        "total_turnover": sum(float(item["turnover"] or 0.0) for item in summaries),
        "total_fees": sum(float(item["fees"] or 0.0) for item in summaries),
        "total_funding": sum(float(item["funding"] or 0.0) for item in summaries),
        "total_episode_contribution": sum(float(item["total_episode_contribution"] or 0.0) for item in summaries),
        "median_episode_contribution": median(episodes) if episodes else None,
        "best_episode": max(episodes) if episodes else None,
        "worst_episode": min(episodes) if episodes else None,
        "top1_absolute_contribution_concentration": max((abs(value) for value in episodes), default=0.0) / total_abs if total_abs else 0.0,
        "max_attribution_reconciliation_error_usd": max(
            (abs(float(item["attribution_reconciliation_error_usd"])) for item in summaries),
            default=0.0,
        ),
        "window_return_aggregation": "descriptive reset-window statistics; not summed portfolio return and not compounded live performance",
    }
