"""Certify a canonical replay manifest from explicit run evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.replay_provenance import (
    LevelAEligibilityError,
    build_manifest,
    certify_level_a,
    sha256_file,
    validate_manifest_document,
    write_canonical_json,
)


def _unique_model_artifacts(trace: dict) -> list[dict]:
    seen: dict[tuple[str, str], dict] = {}
    for record in trace.get("records", []):
        path = record.get("model_path")
        digest = record.get("sha256")
        if not path or not digest:
            continue
        key = (str(path), str(digest))
        artifact = seen.setdefault(
            key,
            {
                "path": str(path),
                "sha256": str(digest),
                "size_bytes": record.get("size_bytes"),
            },
        )
        for field in (
            "as_of",
            "train_start",
            "train_end",
            "validation_start",
            "validation_end",
            "threshold",
            "validation_cum",
            "label_horizon_days",
            "validation_sessions",
            "features",
        ):
            if field in record and field not in artifact:
                artifact[field] = record[field]
    return [seen[key] for key in sorted(seen)]


def resolve_model_usage(trace: dict) -> tuple[str, list[dict], dict]:
    """Resolve model usage only from explicit invocation/outcome evidence."""

    outcomes = trace.get("outcome_counts") or {}
    scheduled_count = trace.get("scheduled_decision_count")
    invocation_count = trace.get("invocation_count")
    if trace.get("tracing_enabled") is not True:
        raise ValueError("tracing_not_enabled")
    if not isinstance(scheduled_count, int) or not isinstance(invocation_count, int):
        raise ValueError("invocation_counts_missing")
    if outcomes.get("failed", 0):
        raise ValueError(f"model_invocation_failed:{outcomes.get('failed', 0)}")
    if invocation_count != scheduled_count:
        raise ValueError("model_invocation_incomplete")
    artifacts = _unique_model_artifacts(trace)
    mode = "none" if scheduled_count == 0 else "artifacts"
    if mode == "artifacts" and not artifacts:
        raise ValueError("model_usage_incomplete")
    return mode, artifacts, {
        "scheduled_sol_decisions": scheduled_count,
        "sol_invocation_outcomes": outcomes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--generation-evidence", type=Path, required=True)
    parser.add_argument("--sanitized-config", type=Path, required=True)
    parser.add_argument("--market-db", type=Path, required=True)
    parser.add_argument("--dependency-lock", type=Path, required=True)
    parser.add_argument("--strategy-spec", type=Path, required=True)
    parser.add_argument("--feature-inventory", type=Path, required=True)
    parser.add_argument("--model-usage", type=Path, required=True)
    parser.add_argument("--data-metadata", type=Path, required=True)
    parser.add_argument("--data-quality", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--command-json", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    args = parser.parse_args()
    command = json.loads(args.command_json)
    generation = json.loads(args.generation_evidence.read_text(encoding="utf-8"))
    feature_inventory = json.loads(args.feature_inventory.read_text(encoding="utf-8"))
    model_usage = json.loads(args.model_usage.read_text(encoding="utf-8"))
    if not isinstance(feature_inventory.get("feature_artifacts"), list):
        parser.error("feature inventory has no feature_artifacts list")
    try:
        model_usage_kind, model_artifacts, usage_evidence = resolve_model_usage(model_usage)
    except ValueError as exc:
        print(json.dumps({"model_invocation_failed": True, "reason": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2
    evidence_paths = {
        "config": args.sanitized_config,
        "data_metadata": args.data_metadata,
        "data_quality": args.data_quality,
        "feature_inventory": args.feature_inventory,
        "model_usage": args.model_usage,
        "runtime": args.runtime,
        "dependency_lock": args.dependency_lock,
    }
    known_evidence = {
        "evidence_files": {
            name: {"path": path.as_posix(), "sha256": sha256_file(path)}
            for name, path in sorted(evidence_paths.items())
        },
        "model_usage_records": len(model_usage.get("records", [])),
        "model_usage_mode": model_usage_kind,
        **usage_evidence,
        "data_quality_status": json.loads(args.data_quality.read_text(encoding="utf-8"))["status"],
    }
    manifest = build_manifest(
        repo_root=args.repo_root,
        report_path=args.report,
        mode="fast_historical_replay",
        replay_start=args.start,
        replay_end=args.end,
        timezone="UTC",
        execution_implementation="ComparisonMockExecution",
        execution_profile="legacy_mock_compatible",
        execution_semantics_version="phase-0-mock-v1",
        deterministic_id_policy="deterministic MockExecution client-order identities",
        sanitized_config_path=args.sanitized_config,
        market_db_path=args.market_db,
        model_artifacts=model_artifacts,
        model_artifacts_complete=True,
        model_usage=model_usage_kind,
        feature_artifacts=feature_inventory["feature_artifacts"],
        feature_artifacts_complete=True,
        dependency_lock_file=args.dependency_lock,
        command=command,
        artifact_role="canonical_replay_output",
        artifact_status="observed",
        accepted_by_spec=False,
        strategy_spec_path=args.strategy_spec,
        generation_metadata=generation,
        known_evidence=known_evidence,
    )
    try:
        certified = certify_level_a(
            manifest,
            repo_root=args.repo_root,
            strategy_spec_path=args.strategy_spec,
        )
    except LevelAEligibilityError as exc:
        print(json.dumps({"level_a_eligible": False, "missing": list(exc.missing)}, sort_keys=True), file=sys.stderr)
        return 2
    validate_manifest_document(certified, args.repo_root / "artifacts/replay/manifest.schema.json")
    write_canonical_json(args.output, certified)
    print(certified["report_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
