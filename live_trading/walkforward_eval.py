"""Run a frozen ETH paired experiment across an explicit window batch.

This remains research tooling only. It never changes live allocation semantics
or tunes shadow-score parameters. Every window uses the canonical paired
experiment runner, and the batch plan is frozen before the first replay. A
historical window is only genuinely OOS if it was not used during
strategy/model development; this module does not establish that fact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from copy import deepcopy
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from tools.experiment_provenance import build_experiment_manifest, build_config_identity
from tools.experiment_runner import (
    build_environment_identity,
    build_execution_identity,
    run_experiment,
)
from tools.replay_provenance import canonical_json_bytes, sha256_file, write_canonical_json

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT
RESEARCH_CONTEXTS = {"DISCOVERY_REUSE", "CROSS_WINDOW_ROBUSTNESS"}
ETH_CHANGED_VARIABLE = [
    {
        "scope": "execution",
        "locator": "no_grid_preempt_trend_for.ETH",
        "baseline_value": False,
        "experiment_value": True,
    }
]
ETH_HYPOTHESIS = (
    "Blocking an ETH grid signal from preempting an active trend may improve "
    "portfolio outcomes by preserving the incumbent trend leg instead of "
    "immediately replacing it with the ETH grid leg."
)
ETH_EXPECTED_EFFECT = {
    "metric": "final_equity",
    "direction": "increase",
    "description": (
        "The pre-registered ETH selective-preemption hypothesis is evaluated "
        "without claiming a result."
    ),
    "attribution": "SINGLE_VARIABLE_EFFECT",
}
OOS_SEMANTICS = (
    "Historical OOS status requires independent evidence that the window was "
    "not used in strategy/model development. This tool does not establish that fact."
)
BATCH_SCHEMA_VERSION = "1.0"
_BATCH_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,110}$")


@dataclass(frozen=True)
class EvaluationWindow:
    start: datetime
    end: datetime

    @property
    def key(self) -> str:
        return f"{self.start.date().isoformat()}__{self.end.date().isoformat()}"


def _utc_date(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def build_non_overlapping_windows(
    start: datetime,
    end: datetime,
    *,
    window_days: int,
    keep_partial: bool = False,
) -> list[EvaluationWindow]:
    """Partition [start, end) into fixed non-overlapping calendar windows."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end must be timezone-aware")
    if end <= start:
        raise ValueError("end must be after start")
    if int(window_days) <= 0:
        raise ValueError("window_days must be positive")

    width = timedelta(days=int(window_days))
    out: list[EvaluationWindow] = []
    cursor = start
    while cursor < end:
        nxt = min(cursor + width, end)
        if nxt - cursor < width and not keep_partial:
            break
        out.append(EvaluationWindow(cursor, nxt))
        cursor = nxt
    return out


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


@contextmanager
def preserve_files(paths: Iterable[Path]) -> Iterator[None]:
    """Restore selected files byte-for-byte after temporary research writes."""
    snapshots: dict[Path, bytes | None] = {}
    for raw_path in paths:
        path = Path(raw_path)
        snapshots[path] = path.read_bytes() if path.exists() else None
    try:
        yield
    finally:
        for path, payload in snapshots.items():
            if payload is None:
                if path.exists():
                    path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)


def summarize_window(
    *,
    window: EvaluationWindow,
    baseline: dict[str, Any],
    eth_selective: dict[str, Any],
    shadow: dict[str, Any],
    experiment_id: str | None = None,
    intent_identity: str | None = None,
    manifest_identity: str | None = None,
    completed_manifest_path: str | None = None,
    shadow_artifact_identity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a compact, calculation-only comparison for one window."""
    bp = baseline["performance"]
    ep = eth_selective["performance"]
    decisions = list(shadow.get("decisions", []))
    by_coin: dict[str, dict[str, Any]] = {}
    for row in decisions:
        coin = str(row.get("candidate_coin") or "UNKNOWN")
        bucket = by_coin.setdefault(
            coin,
            {
                "count": 0,
                "switch": 0,
                "hold": 0,
                "indeterminate": 0,
                "observe_only": 0,
                "score_deltas": [],
            },
        )
        bucket["count"] += 1
        rec = str(row.get("recommendation") or "observe_only")
        if rec in {"switch", "hold", "indeterminate", "observe_only"}:
            bucket[rec] += 1
        delta = row.get("score_delta")
        if delta is not None:
            bucket["score_deltas"].append(float(delta))

    for bucket in by_coin.values():
        values = bucket.pop("score_deltas")
        bucket["mean_score_delta"] = (
            round(sum(values) / len(values), 6) if values else None
        )
        bucket["min_score_delta"] = round(min(values), 6) if values else None
        bucket["max_score_delta"] = round(max(values), 6) if values else None

    return {
        "window": {
            "start": window.start.isoformat(),
            "end": window.end.isoformat(),
            "days": int((window.end - window.start).total_seconds() // 86400),
        },
        "baseline": {
            "return_pct": float(bp["return_pct"]),
            "max_drawdown_pct": float(bp["max_drawdown_pct"]),
            "fills": int(bp["fills"]),
            "turnover": float(bp["turnover"]),
        },
        "eth_selective": {
            "return_pct": float(ep["return_pct"]),
            "max_drawdown_pct": float(ep["max_drawdown_pct"]),
            "fills": int(ep["fills"]),
            "turnover": float(ep["turnover"]),
        },
        "delta": {
            "return_pct_points": round(
                float(ep["return_pct"]) - float(bp["return_pct"]), 4
            ),
            "max_drawdown_pct_points": round(
                float(ep["max_drawdown_pct"]) - float(bp["max_drawdown_pct"]), 4
            ),
            "fills": int(ep["fills"]) - int(bp["fills"]),
            "turnover": round(float(ep["turnover"]) - float(bp["turnover"]), 4),
        },
        "shadow": {
            "score_version": shadow.get("score_version"),
            "hysteresis": shadow.get("hysteresis"),
            "actual_preemptions": int(shadow.get("actual_preemptions", 0)),
            "recommendations": dict(shadow.get("recommendations", {})),
            "by_candidate_coin": by_coin,
        },
        "experiment_id": experiment_id,
        "intent_identity": intent_identity,
        "manifest_identity": manifest_identity,
        "completed_manifest_path": completed_manifest_path,
        "shadow_artifact_identity": shadow_artifact_identity,
    }


def aggregate_windows(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    items = list(rows)
    deltas = [float(row["delta"]["return_pct_points"]) for row in items]
    dd_deltas = [float(row["delta"]["max_drawdown_pct_points"]) for row in items]
    ordered = sorted(deltas)
    if not ordered:
        median = None
    elif len(ordered) % 2 == 1:
        median = round(ordered[len(ordered) // 2], 4)
    else:
        mid = len(ordered) // 2
        median = round((ordered[mid - 1] + ordered[mid]) / 2, 4)
    return {
        "windows": len(items),
        "eth_selective_return_better": sum(delta > 0 for delta in deltas),
        "eth_selective_return_worse": sum(delta < 0 for delta in deltas),
        "eth_selective_return_tied": sum(delta == 0 for delta in deltas),
        # Less-negative drawdown is numerically greater, so positive delta means improvement.
        "eth_selective_drawdown_better": sum(delta > 0 for delta in dd_deltas),
        "mean_return_delta_pct_points": (
            round(sum(deltas) / len(deltas), 4) if deltas else None
        ),
        "median_return_delta_pct_points": median,
        "total_actual_preemptions": sum(
            int(row["shadow"]["actual_preemptions"]) for row in items
        ),
    }


class WalkforwardEvaluationError(RuntimeError):
    """Raised when a canonical cross-window batch cannot complete safely."""


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _non_empty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise WalkforwardEvaluationError(f"{field} must be a non-empty trimmed string")
    return value


def validate_research_context(value: str) -> str:
    """Return one of the conservative research contexts allowed by the tool."""
    context = _non_empty(value, "research_context")
    if context not in RESEARCH_CONTEXTS:
        raise WalkforwardEvaluationError(
            "research_context must be DISCOVERY_REUSE or CROSS_WINDOW_ROBUSTNESS"
        )
    return context


def _validate_batch_id(value: str) -> str:
    batch_id = _non_empty(value, "batch_id")
    if not _BATCH_ID_RE.fullmatch(batch_id):
        raise WalkforwardEvaluationError(
            "batch_id must use a stable filename-safe identifier of at most 111 characters"
        )
    return batch_id


def _git_output(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise WalkforwardEvaluationError(f"git query failed: {' '.join(args)}")
    return result.stdout.strip()


def _assert_clean_worktree() -> None:
    status = _git_output("status", "--porcelain=v1", "--untracked-files=all")
    if status:
        raise WalkforwardEvaluationError("worktree must be clean before batch execution")


def _registered_worktree_roots() -> tuple[Path, ...]:
    """Return every registered worktree root, failing closed on query errors."""
    result = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise WalkforwardEvaluationError("unable to query registered git worktrees")
    roots: list[Path] = []
    for line in result.stdout.splitlines():
        if not line.startswith("worktree "):
            continue
        raw_path = line[len("worktree ") :].strip()
        if not raw_path:
            raise WalkforwardEvaluationError("git worktree query returned an empty root")
        roots.append(Path(raw_path).resolve())
    if not roots:
        raise WalkforwardEvaluationError("git worktree query returned no registered roots")
    return tuple(roots)


def _prepare_artifact_root(artifact_root: str | Path) -> Path:
    resolved = Path(artifact_root).resolve()
    for worktree_root in _registered_worktree_roots():
        if resolved == worktree_root or resolved.is_relative_to(worktree_root):
            raise WalkforwardEvaluationError(
                "artifact_root must be outside every registered repository worktree"
            )
    if resolved.exists():
        if not resolved.is_dir() or any(resolved.iterdir()):
            raise WalkforwardEvaluationError(
                "artifact_root must be a fresh or empty directory"
            )
    else:
        resolved.mkdir(parents=True)
    return resolved


def _load_config(path: Path) -> dict[str, Any]:
    resolved = path.resolve()
    if resolved == (ROOT / "live_config.json").resolve():
        raise WalkforwardEvaluationError("live_config.json is not an experiment config input")
    if not resolved.is_file():
        raise WalkforwardEvaluationError(f"config file is missing: {resolved}")
    try:
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WalkforwardEvaluationError("config file is not readable JSON") from exc
    if not isinstance(value, dict):
        raise WalkforwardEvaluationError("experiment config must be a JSON object")
    return value


def _validate_input_files(
    *,
    config_path: Path,
    market_db_path: Path,
    dependency_lock_path: Path,
) -> tuple[dict[str, Any], str, dict[str, str], dict[str, Any]]:
    config = _load_config(config_path)
    market_db = market_db_path.resolve()
    if not market_db.is_file():
        raise WalkforwardEvaluationError(f"market DB file is missing: {market_db}")
    dependency_lock = dependency_lock_path.resolve()
    if not dependency_lock.is_file():
        raise WalkforwardEvaluationError(
            f"dependency lock file is missing: {dependency_lock}"
        )
    return (
        config,
        sha256_file(market_db),
        build_config_identity(config),
        build_environment_identity(dependency_lock_path=dependency_lock),
    )


def _window_boundary(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _timestamp_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )


def _window_dir_name(index: int, window: EvaluationWindow) -> str:
    return f"{index:03d}__{window.key}"


def _window_manifest(
    *,
    batch_id: str,
    index: int,
    window: EvaluationWindow,
    base_repo_sha: str,
    base_tree_identity: str,
    data_sha256: str,
    config_identity: dict[str, str],
    environment_identity: dict[str, Any],
    execution_profile: str,
    generation_timestamp: str,
) -> dict[str, Any]:
    start = _window_boundary(window.start)
    end = _window_boundary(window.end)
    execution_identity = build_execution_identity(
        start=start,
        end=end,
        execution_profile=execution_profile,
        legacy_live=False,
        disable_grid=[],
        no_grid_preempt_trend=False,
        no_grid_preempt_trend_for=["ETH"],
    )
    return build_experiment_manifest(
        experiment_id=f"{batch_id}.w{index:03d}",
        base_repo_sha=base_repo_sha,
        base_tree_identity=base_tree_identity,
        data_sha256=data_sha256,
        config_identity=config_identity,
        hypothesis=ETH_HYPOTHESIS,
        changed_variable=deepcopy(ETH_CHANGED_VARIABLE),
        expected_effect=ETH_EXPECTED_EFFECT,
        execution_semantics_or_adapter_identity=execution_identity,
        determinism_policy={"mode": "DETERMINISTIC_NO_RNG", "ordering": "canonical"},
        seed=None,
        generation_timestamp=generation_timestamp,
        environment_identity=environment_identity,
    )


def _build_batch_plan(
    *,
    batch_id: str,
    start: datetime,
    end: datetime,
    window_days: int,
    keep_partial: bool,
    research_context: str,
    execution_profile: str,
    base_repo_sha: str,
    base_tree_identity: str,
    data_sha256: str,
    config_identity: dict[str, str],
    environment_identity: dict[str, Any],
    windows: list[EvaluationWindow],
) -> dict[str, Any]:
    window_specs = [
        {
            "index": index,
            "key": window.key,
            "start": _window_boundary(window.start),
            "end": _window_boundary(window.end),
            "experiment_id": f"{batch_id}.w{index:03d}",
        }
        for index, window in enumerate(windows)
    ]
    plan: dict[str, Any] = {
        "schema_version": BATCH_SCHEMA_VERSION,
        "batch_id": batch_id,
        "status": "PLANNED",
        "research_context": research_context,
        "oos_claim": False,
        "oos_semantics": OOS_SEMANTICS,
        "base_repo_sha": base_repo_sha,
        "base_tree_identity": base_tree_identity,
        "data_sha256": data_sha256,
        "config_identity": config_identity,
        "environment_identity": environment_identity,
        "hypothesis": ETH_HYPOTHESIS,
        "changed_variable": deepcopy(ETH_CHANGED_VARIABLE),
        "expected_effect": deepcopy(ETH_EXPECTED_EFFECT),
        "execution_profile": execution_profile,
        "legacy_live": False,
        "requested_start": _window_boundary(start),
        "requested_end": _window_boundary(end),
        "window_days": int(window_days),
        "keep_partial": bool(keep_partial),
        "windows": window_specs,
    }
    plan["batch_plan_identity"] = _sha256_bytes(canonical_json_bytes(plan))
    return plan


def _run_shadow_audit(
    baseline_report_path: Path,
    *,
    config_path: Path,
    market_db_path: Path,
) -> dict[str, Any]:
    """Run the frozen shadow v1 audit against a canonical baseline report."""
    from .config import LiveConfig
    from .historical_data import HistoricalDataProvider
    from .shadow_replay import _utc, build_shadow_audit

    report = _load_json(baseline_report_path)
    start = _utc(report["start"])
    end = _utc(report["end"])
    cfg = LiveConfig.load(config_path)
    hist = HistoricalDataProvider(start, end, db_path=market_db_path)
    return build_shadow_audit(report, cfg=cfg, hist=hist)


def run_window(
    window: EvaluationWindow,
    *,
    index: int,
    planned_manifest: dict[str, Any],
    artifact_root: Path,
    config_path: Path,
    market_db_path: Path,
    dependency_lock_path: Path,
    execution_profile: str,
) -> dict[str, Any]:
    """Run one canonical paired experiment and its derived shadow audit."""
    run_dir = artifact_root / "windows" / _window_dir_name(index, window)
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    run_dir.mkdir(parents=True, exist_ok=False)
    start = _window_boundary(window.start)
    end = _window_boundary(window.end)
    completed_manifest = run_experiment(
        planned_manifest,
        config_path=config_path,
        baseline_config_path=config_path,
        market_db_path=market_db_path,
        run_dir=run_dir,
        start=start,
        end=end,
        completion_timestamp=_timestamp_now(),
        dependency_lock_path=dependency_lock_path,
        execution_profile=execution_profile,
        legacy_live=False,
        disable_grid=[],
        no_grid_preempt_trend=False,
        no_grid_preempt_trend_for=["ETH"],
    )

    baseline_report_path = run_dir / "baseline" / "report.json"
    experiment_report_path = run_dir / "report.json"
    shadow = _run_shadow_audit(
        baseline_report_path,
        config_path=config_path,
        market_db_path=market_db_path,
    )
    shadow_path = run_dir / "shadow_v1.json"
    write_canonical_json(shadow_path, shadow)
    shadow_relative_path = shadow_path.relative_to(artifact_root).as_posix()
    completed_relative_path = (run_dir / "manifest.completed.json").relative_to(
        artifact_root
    ).as_posix()
    return summarize_window(
        window=window,
        baseline=_load_json(baseline_report_path),
        eth_selective=_load_json(experiment_report_path),
        shadow=shadow,
        experiment_id=completed_manifest["experiment_id"],
        intent_identity=completed_manifest["intent_identity"],
        manifest_identity=completed_manifest["manifest_identity"],
        completed_manifest_path=completed_relative_path,
        shadow_artifact_identity={
            "path": shadow_relative_path,
            "sha256": sha256_file(shadow_path),
            "size_bytes": shadow_path.stat().st_size,
        },
    )


def run_batch(
    *,
    batch_id: str,
    start: str | datetime,
    end: str | datetime,
    window_days: int,
    research_context: str,
    config_path: str | Path,
    market_db_path: str | Path,
    dependency_lock_path: str | Path,
    artifact_root: str | Path,
    execution_profile: str,
    keep_partial: bool = False,
) -> dict[str, Any]:
    """Freeze and execute one canonical cross-window batch."""
    batch_id = _validate_batch_id(batch_id)
    research_context = validate_research_context(research_context)
    execution_profile = _non_empty(execution_profile, "execution_profile")
    start_dt = _utc_date(start) if isinstance(start, str) else start.astimezone(timezone.utc)
    end_dt = _utc_date(end) if isinstance(end, str) else end.astimezone(timezone.utc)
    windows = build_non_overlapping_windows(
        start_dt,
        end_dt,
        window_days=window_days,
        keep_partial=keep_partial,
    )
    if not windows:
        raise WalkforwardEvaluationError("no valid evaluation windows in requested interval")

    _assert_clean_worktree()
    config = Path(config_path).resolve()
    market_db = Path(market_db_path).resolve()
    dependency_lock = Path(dependency_lock_path).resolve()
    config_value, data_sha256, config_identity, environment_identity = _validate_input_files(
        config_path=config,
        market_db_path=market_db,
        dependency_lock_path=dependency_lock,
    )
    del config_value
    base_repo_sha = _git_output("rev-parse", "HEAD")
    base_tree_identity = _git_output("rev-parse", "HEAD^{tree}")
    artifact_root_path = _prepare_artifact_root(artifact_root)
    generation_timestamp = _timestamp_now()
    plan = _build_batch_plan(
        batch_id=batch_id,
        start=start_dt,
        end=end_dt,
        window_days=window_days,
        keep_partial=keep_partial,
        research_context=research_context,
        execution_profile=execution_profile,
        base_repo_sha=base_repo_sha,
        base_tree_identity=base_tree_identity,
        data_sha256=data_sha256,
        config_identity=config_identity,
        environment_identity=environment_identity,
        windows=windows,
    )
    manifest_by_index = {
        index: _window_manifest(
            batch_id=batch_id,
            index=index,
            window=window,
            base_repo_sha=base_repo_sha,
            base_tree_identity=base_tree_identity,
            data_sha256=data_sha256,
            config_identity=config_identity,
            environment_identity=environment_identity,
            execution_profile=execution_profile,
            generation_timestamp=generation_timestamp,
        )
        for index, window in enumerate(windows)
    }
    batch_planned_path = artifact_root_path / "batch.planned.json"
    write_canonical_json(batch_planned_path, plan)

    rows: list[dict[str, Any]] = []
    for index, window in enumerate(windows):
        rows.append(
            run_window(
                window,
                index=index,
                planned_manifest=manifest_by_index[index],
                artifact_root=artifact_root_path,
                config_path=config,
                market_db_path=market_db,
                dependency_lock_path=dependency_lock,
                execution_profile=execution_profile,
            )
        )

    completed = dict(plan)
    completed["status"] = "COMPLETED"
    completed["window_results"] = rows
    completed["aggregate"] = aggregate_windows(rows)
    write_canonical_json(artifact_root_path / "batch.completed.json", completed)
    return completed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--start", required=True, help="UTC start, inclusive")
    parser.add_argument("--end", required=True, help="UTC end, exclusive")
    parser.add_argument("--window-days", required=True, type=int)
    parser.add_argument(
        "--research-context",
        required=True,
        choices=sorted(RESEARCH_CONTEXTS),
    )
    parser.add_argument("--config-path", required=True)
    parser.add_argument("--market-db", required=True)
    parser.add_argument("--dependency-lock", required=True)
    parser.add_argument("--artifact-root", required=True)
    parser.add_argument("--execution-profile", required=True)
    parser.add_argument("--keep-partial", action="store_true")
    args = parser.parse_args()

    completed = run_batch(
        batch_id=args.batch_id,
        start=args.start,
        end=args.end,
        window_days=args.window_days,
        research_context=args.research_context,
        config_path=args.config_path,
        market_db_path=args.market_db,
        dependency_lock_path=args.dependency_lock,
        artifact_root=args.artifact_root,
        execution_profile=args.execution_profile,
        keep_partial=args.keep_partial,
    )
    print(json.dumps(completed, ensure_ascii=False, indent=2))
    print(f"batch_completed={Path(args.artifact_root).resolve() / 'batch.completed.json'}")


if __name__ == "__main__":
    main()
