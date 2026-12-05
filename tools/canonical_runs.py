"""Deterministic comparison of two isolated canonical replay runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.replay_provenance import sha256_file, write_canonical_json


def _compare_bytes(left: Path, right: Path) -> dict[str, Any]:
    left_bytes = left.read_bytes() if left.is_file() else None
    right_bytes = right.read_bytes() if right.is_file() else None
    return {
        "left_exists": left_bytes is not None,
        "right_exists": right_bytes is not None,
        "left_sha256": sha256_file(left) if left.is_file() else None,
        "right_sha256": sha256_file(right) if right.is_file() else None,
        "left_size_bytes": len(left_bytes) if left_bytes is not None else None,
        "right_size_bytes": len(right_bytes) if right_bytes is not None else None,
        "byte_identical": left_bytes is not None and left_bytes == right_bytes,
    }


def compare_canonical_runs(run_a: str | Path, run_b: str | Path) -> dict[str, Any]:
    """Compare immutable evidence files without normalizing report bytes."""

    a = Path(run_a)
    b = Path(run_b)
    report = _compare_bytes(a / "report.json", b / "report.json")
    model_usage = _compare_bytes(a / "model-usage.json", b / "model-usage.json")
    feature_inventory = _compare_bytes(a / "feature-inventory.json", b / "feature-inventory.json")
    runtime = _compare_bytes(a / "runtime.json", b / "runtime.json")
    data_metadata = _compare_bytes(a / "data-metadata.json", b / "data-metadata.json")
    result = {
        "schema_version": "1.0",
        "report": report,
        "model_usage": model_usage,
        "feature_inventory": feature_inventory,
        "runtime": runtime,
        "data_metadata": data_metadata,
    }
    result["all_evidence_identical"] = all(
        item["byte_identical"] for item in result.values() if isinstance(item, dict) and "byte_identical" in item
    )
    result["report_sha256_equal"] = report["left_sha256"] == report["right_sha256"]
    result["model_hashes_equal"] = model_usage["left_sha256"] == model_usage["right_sha256"]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-a", type=Path, required=True)
    parser.add_argument("--run-b", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare_canonical_runs(args.run_a, args.run_b)
    write_canonical_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return 0 if result["all_evidence_identical"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
