from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from tools import build_canonical_manifest
from tools.replay_provenance import sha256_file


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def _write_minimal_market_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        for table, timestamp_column in (
            ("candles", "ts_utc"),
            ("binance_futures_klines", "open_time"),
            ("funding", "funding_time"),
            ("dvol", "ts_utc"),
        ):
            conn.execute(
                f'CREATE TABLE "{table}" ("{timestamp_column}" TEXT)'
            )
        conn.commit()
    finally:
        conn.close()


def test_build_canonical_manifest_main_smoke(tmp_path: Path, monkeypatch) -> None:
    """Exercise the real CLI path through concrete Level-A re-verification."""

    repo_root = Path(__file__).resolve().parents[1]
    report = tmp_path / "report.json"
    sanitized_config = tmp_path / "config.json"
    market_db = tmp_path / "market.db"
    dependency_lock = tmp_path / "requirements.lock"
    strategy_spec = tmp_path / "strategy.md"
    feature_artifact = tmp_path / "feature.json"
    feature_inventory = tmp_path / "feature_inventory.json"
    model_usage = tmp_path / "model_usage.json"
    generation_evidence = tmp_path / "generation.json"
    data_metadata = tmp_path / "data_metadata.json"
    data_quality = tmp_path / "data_quality.json"
    runtime = tmp_path / "runtime.json"
    output = tmp_path / "manifest.json"

    report.write_text("{}", encoding="utf-8")
    sanitized_config.write_text("{}", encoding="utf-8")
    dependency_lock.write_text("pytest==9.1.1\n", encoding="utf-8")
    strategy_spec.write_text("# smoke strategy\n", encoding="utf-8")
    feature_artifact.write_text("{}", encoding="utf-8")
    _write_minimal_market_db(market_db)

    _write_json(
        feature_inventory,
        {
            "feature_artifacts": [
                {
                    "path": str(feature_artifact),
                    "sha256": sha256_file(feature_artifact),
                    "size_bytes": feature_artifact.stat().st_size,
                }
            ]
        },
    )
    _write_json(
        model_usage,
        {
            "tracing_enabled": True,
            "scheduled_decision_count": 0,
            "invocation_count": 0,
            "outcome_counts": {},
            "records": [],
        },
    )
    _write_json(
        generation_evidence,
        {
            "git_commit_sha": "1" * 40,
            "git_tree_sha": "2" * 40,
            "branch_or_ref": "smoke",
            "dirty": False,
        },
    )
    _write_json(data_metadata, {"status": "ok"})
    _write_json(data_quality, {"status": "OK"})
    _write_json(runtime, {"python": "test"})

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_canonical_manifest",
            "--repo-root",
            str(repo_root),
            "--report",
            str(report),
            "--output",
            str(output),
            "--generation-evidence",
            str(generation_evidence),
            "--sanitized-config",
            str(sanitized_config),
            "--market-db",
            str(market_db),
            "--dependency-lock",
            str(dependency_lock),
            "--strategy-spec",
            str(strategy_spec),
            "--feature-inventory",
            str(feature_inventory),
            "--model-usage",
            str(model_usage),
            "--data-metadata",
            str(data_metadata),
            "--data-quality",
            str(data_quality),
            "--runtime",
            str(runtime),
            "--command-json",
            '["python","-m","live_trading.replay_engine"]',
            "--start",
            "2026-01-01",
            "--end",
            "2026-01-02",
        ],
    )

    assert build_canonical_manifest.main() == 0
    manifest = json.loads(output.read_text(encoding="utf-8"))
    assert manifest["reproducibility_classification"] == "A_CANONICAL"
    assert manifest["artifact_status"] == "canonical"
    assert manifest["strategy_spec_sha256"] == sha256_file(strategy_spec)
