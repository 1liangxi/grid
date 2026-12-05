"""Build a deterministic replay provenance manifest from explicit evidence."""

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
    write_canonical_json,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode")
    parser.add_argument("--start", dest="replay_start")
    parser.add_argument("--end", dest="replay_end")
    parser.add_argument("--timezone")
    parser.add_argument("--execution-implementation")
    parser.add_argument("--execution-profile")
    parser.add_argument("--execution-semantics-version")
    parser.add_argument("--deterministic-id-policy")
    parser.add_argument("--sanitized-config", type=Path)
    parser.add_argument("--market-db", type=Path)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--model-usage", choices=("artifacts", "none"))
    parser.add_argument("--model-artifacts-complete", action="store_const", const=True, default=None)
    parser.add_argument("--feature-artifacts-json")
    parser.add_argument("--feature-artifacts-complete", action="store_const", const=True, default=None)
    parser.add_argument("--strategy-spec", type=Path)
    parser.add_argument("--dependency-lock", type=Path)
    parser.add_argument("--command-json", help="JSON array containing the exact argv")
    parser.add_argument("--scenario-json")
    parser.add_argument("--performance-json")
    parser.add_argument(
        "--certify-level-a",
        action="store_true",
        help="certify only when every Level A evidence gate passes; otherwise write nothing",
    )
    args = parser.parse_args()

    command = json.loads(args.command_json) if args.command_json else None
    scenario = json.loads(args.scenario_json) if args.scenario_json else None
    performance = json.loads(args.performance_json) if args.performance_json else None
    feature_artifacts = json.loads(args.feature_artifacts_json) if args.feature_artifacts_json else None
    if feature_artifacts is not None and not isinstance(feature_artifacts, list):
        parser.error("--feature-artifacts-json must be a JSON array")
    manifest = build_manifest(
        repo_root=args.repo_root,
        report_path=args.report,
        mode=args.mode,
        replay_start=args.replay_start,
        replay_end=args.replay_end,
        timezone=args.timezone,
        execution_implementation=args.execution_implementation,
        execution_profile=args.execution_profile,
        execution_semantics_version=args.execution_semantics_version,
        deterministic_id_policy=args.deterministic_id_policy,
        sanitized_config_path=args.sanitized_config,
        market_db_path=args.market_db,
        model_dir=args.model_dir,
        model_artifacts_complete=args.model_artifacts_complete,
        model_usage=args.model_usage,
        feature_artifacts=feature_artifacts,
        feature_artifacts_complete=args.feature_artifacts_complete,
        strategy_spec_path=args.strategy_spec,
        dependency_lock_file=args.dependency_lock,
        command=command,
        scenario=scenario,
        performance_summary=performance,
    )
    if args.certify_level_a:
        try:
            manifest = certify_level_a(
                manifest,
                repo_root=args.repo_root,
                strategy_spec_path=args.strategy_spec,
                model_dir=args.model_dir,
            )
        except LevelAEligibilityError as exc:
            print(
                json.dumps(
                    {"level_a_eligible": False, "missing": list(exc.missing)},
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                file=sys.stderr,
            )
            return 2
    write_canonical_json(args.output, manifest)
    print(manifest["report_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
