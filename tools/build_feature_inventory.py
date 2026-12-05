"""Build a deterministic inventory of replay feature implementation inputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.replay_provenance import collect_file_inventory, write_canonical_json


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--feature-order-json", required=True)
    parser.add_argument("--paths", nargs="+", required=True)
    parser.add_argument("--roles-json", help="JSON object mapping logical paths to roles")
    args = parser.parse_args()
    feature_order = json.loads(args.feature_order_json)
    if not isinstance(feature_order, list) or not all(isinstance(item, str) for item in feature_order):
        parser.error("--feature-order-json must be a JSON array of strings")
    roles = json.loads(args.roles_json) if args.roles_json else None
    if roles is not None and not isinstance(roles, dict):
        parser.error("--roles-json must be a JSON object")
    artifacts = collect_file_inventory(args.repo_root, args.paths, roles=roles)
    write_canonical_json(
        args.output,
        {
            "schema_version": "1.0",
            "feature_order": feature_order,
            "feature_artifacts": artifacts,
        },
    )
    print("feature_inventory=" + str(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
