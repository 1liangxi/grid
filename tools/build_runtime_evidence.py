"""Write deterministic runtime evidence for an isolated replay run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.replay_provenance import collect_git_metadata, collect_runtime_metadata, write_canonical_json


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--dependency-lock", type=Path, required=True)
    parser.add_argument("--generation-evidence", type=Path, required=True)
    parser.add_argument("--command-json", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    command = json.loads(args.command_json)
    if not isinstance(command, list) or not all(isinstance(item, str) for item in command):
        parser.error("--command-json must be a JSON array of strings")
    generation = json.loads(args.generation_evidence.read_text(encoding="utf-8"))
    write_canonical_json(
        args.output,
        {
            "schema_version": "1.0",
            "generation": generation,
            "runtime": collect_runtime_metadata(args.dependency_lock),
            "logical_argv": command,
            "path_policy": {
                "report_path": "<run-dir>/report.json",
                "model_dir": "<run-dir>/models",
                "dataset_cache_dir": "<run-dir>/dataset-cache",
                "provenance_trace": "<run-dir>/model-usage.json",
            },
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
