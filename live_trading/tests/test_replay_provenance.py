from __future__ import annotations

import hashlib
import json
import os
import pickle
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tools.canonical_runs import compare_canonical_runs
from tools.build_canonical_manifest import resolve_model_usage
from tools.data_quality import build_data_quality
from tools.replay_provenance import (
    LevelAEligibilityError,
    build_manifest,
    assess_reproducibility,
    canonical_json_bytes,
    collect_dataset_inputs,
    collect_model_inventory,
    collect_file_inventory,
    collect_sqlite_metadata,
    certify_level_a,
    dataset_cache_from_argv,
    export_sanitized_config,
    sha256_file,
    validate_manifest_document,
)


ROOT = Path(__file__).resolve().parents[2]
DOCUMENTED_ACCEPTED_SHA = "19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276"
FROZEN_ACCEPTED_GIT_BLOB_SHA = "c01057fed7d0aa0324b5703edc896620a96dd24c7ff22aee01d59c7f3ec6f028"


def test_accepted_report_git_blob_has_frozen_sha() -> None:
    relative = Path("artifacts/replay/accepted-2026-08-16/report.json")
    raw = subprocess.run(
        ["git", "cat-file", "blob", f"HEAD:{relative.as_posix()}"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    assert hashlib.sha256(raw).hexdigest() == FROZEN_ACCEPTED_GIT_BLOB_SHA


def test_accepted_manifest_matches_schema_and_preserves_unknowns() -> None:
    manifest_path = ROOT / "artifacts" / "replay" / "accepted-2026-08-16" / "manifest.json"
    schema_path = ROOT / "artifacts" / "replay" / "manifest.schema.json"
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest_document(document, schema_path)
    assert document["report_sha256"] == DOCUMENTED_ACCEPTED_SHA
    assert document["report_size_bytes"] == 26946
    assert document["reproducibility_classification"] == "B_PARTIALLY_RECONSTRUCTABLE"
    assert document["generation_code_sha"] is None
    assert document["config_sha256"] is None
    assert document["market_db_sha256"] is None
    assert document["model_artifacts"] is None
    assert document["replay_command"] is None


def test_sanitized_config_is_deterministic_and_secret_free(tmp_path: Path) -> None:
    raw = {
        "symbols": {"BTC": {"levels": 10, "stepSize": 0.01}},
        "private_key": "never-export",
        "runtime": {"dry_run": True, "wechat_webhook": "secret-url"},
        "nested": [{"apiKey": "secret-key", "value": 3}],
    }
    source = tmp_path / "live_config.json"
    source.write_bytes(canonical_json_bytes(raw))
    first = tmp_path / "one.json"
    second = tmp_path / "two.json"
    first_hash = export_sanitized_config(source, first)
    second_hash = export_sanitized_config(source, second)
    assert first_hash == second_hash
    assert first.read_bytes() == second.read_bytes()
    sanitized = json.loads(first.read_text(encoding="utf-8"))
    assert sanitized == {
        "nested": [{"value": 3}],
        "runtime": {"dry_run": True},
        "symbols": {"BTC": {"levels": 10, "stepSize": 0.01}},
    }


def test_sqlite_inventory_is_stable_and_marks_missing_tables(tmp_path: Path) -> None:
    db = tmp_path / "market.db"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE candles (ts_utc INTEGER, close REAL)")
        connection.execute("INSERT INTO candles VALUES (10, 2.5)")
        connection.execute("CREATE TABLE funding (funding_time INTEGER, funding_rate REAL)")
        connection.execute("INSERT INTO funding VALUES (20, 0.01)")
        connection.commit()
    first = collect_sqlite_metadata(db)
    second = collect_sqlite_metadata(db)
    assert first == second
    assert first["status"] == "ok"
    by_name = {row["name"]: row for row in first["tables"]}
    assert by_name["candles"]["row_count"] == 1
    assert by_name["candles"]["min_timestamp"] == 10
    assert by_name["candles"]["max_timestamp"] == 10
    assert by_name["binance_futures_klines"]["status"] == "missing"
    assert by_name["dvol"]["status"] == "missing"


def test_model_inventory_is_path_sorted_and_metadata_is_recoverable(tmp_path: Path) -> None:
    (tmp_path / "sol_model_20250102T160000Z.pkl").write_bytes(
        pickle.dumps({"as_of": "2025-01-02T16:00:00Z", "threshold": 0.6, "features": ["x"]})
    )
    (tmp_path / "sol_model.pkl").write_bytes(pickle.dumps({"threshold": 0.5}))
    inventory = collect_model_inventory(tmp_path)
    assert [item["path"] for item in inventory] == [
        "sol_model.pkl",
        "sol_model_20250102T160000Z.pkl",
    ]
    assert inventory[1]["as_of"] == "2025-01-02T16:00:00Z"
    assert inventory[1]["threshold"] == 0.6
    assert inventory == collect_model_inventory(tmp_path)


def test_manifest_builder_does_not_autofill_historical_inputs(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_bytes(b"{}")
    manifest = build_manifest(repo_root=tmp_path, report_path=report)
    assert manifest["report_sha256"] == sha256_file(report)
    assert manifest["config_sha256"] is None
    assert manifest["market_db_sha256"] is None
    assert manifest["model_artifacts"] is None
    assert manifest["replay_command"] is None
    assert manifest["reproducibility_classification"] == "UNCLASSIFIED"
    assessment = assess_reproducibility(manifest)
    assert assessment["level_a_eligible"] is False
    assert "dirty_worktree" in assessment["missing"]
    validate_manifest_document(manifest, ROOT / "artifacts" / "replay" / "manifest.schema.json")
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    (model_dir / "sol_model.pkl").write_bytes(pickle.dumps({"threshold": 0.5}))
    inventory_manifest = build_manifest(
        repo_root=tmp_path,
        report_path=report,
        model_dir=model_dir,
    )
    assert inventory_manifest["model_provenance_status"] == "inventory_only"
    assert inventory_manifest["model_artifacts_complete"] is None


def _level_a_fixture() -> dict:
    digest = "a" * 64
    tables = [
        {"name": name, "timestamp_column": column, "status": "ok"}
        for name, column in (
            ("candles", "ts_utc"),
            ("binance_futures_klines", "open_time"),
            ("funding", "funding_time"),
            ("dvol", "ts_utc"),
        )
    ]
    return {
        "artifact_status": "observed",
        "argv": ["python", "-m", "live_trading.replay_engine"],
        "branch_or_ref": "main",
        "config_provenance_status": "known",
        "config_sha256": digest,
        "data_provenance_status": "known",
        "dependency_lock_file": "requirements.lock",
        "dependency_lock_hash": digest,
        "deterministic_id_policy": "sequence-v1",
        "dirty": False,
        "execution_implementation": "MockExecution",
        "feature_artifacts": [{"path": "live_trading/features.py", "sha256": digest}],
        "feature_artifacts_complete": True,
        "feature_provenance_status": "known",
        "generation_code_sha": "b" * 40,
        "generation_dirty_state": False,
        "generation_tree_sha": "c" * 40,
        "git_commit_sha": "b" * 40,
        "git_tree_sha": "c" * 40,
        "market_data_sources": {"provider": "fixture"},
        "market_db_metadata": {"status": "ok"},
        "market_db_schema_version": 1,
        "market_db_sha256": digest,
        "market_db_size_bytes": 10,
        "market_db_tables": tables,
        "mode": "fast_historical_replay",
        "model_artifacts": [{"path": "models/sol.pkl", "sha256": digest, "size_bytes": 10}],
        "model_artifacts_complete": True,
        "model_provenance_status": "known",
        "model_usage": "artifacts",
        "performance_summary": {},
        "platform": "test-platform",
        "python_version": "3.12.0",
        "replay_command": ["python", "-m", "live_trading.replay_engine"],
        "replay_end": "2026-01-02",
        "replay_start": "2026-01-01",
        "reproducibility_classification": "UNCLASSIFIED",
        "report_path": "report.json",
        "report_schema_version": "1",
        "report_sha256": digest,
        "report_size_bytes": 2,
        "sanitized_config_path": "config.sanitized.json",
        "scenario": None,
        "schema_version": "1.0",
        "strategy_spec_sha256": digest,
        "timezone": "UTC",
    }


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        (lambda manifest: manifest.update({"dirty": True}), "dirty_worktree"),
        (lambda manifest: manifest.update({"dependency_lock_hash": None}), "dependency_lock_hash"),
        (
            lambda manifest: manifest.update(
                {"model_provenance_status": "inventory_only", "model_artifacts_complete": None}
            ),
            "model_provenance",
        ),
        (
            lambda manifest: manifest.update(
                {"feature_provenance_status": "unknown", "feature_artifacts_complete": None}
            ),
            "feature_provenance",
        ),
    ],
)
def test_level_a_missing_evidence_fails_closed(mutation, expected: str) -> None:
    manifest = _level_a_fixture()
    mutation(manifest)
    result = assess_reproducibility(manifest)
    assert result["level_a_eligible"] is False
    assert expected in result["missing"]
    assert result["classification"] == "UNCLASSIFIED"


def _materialize_level_a_fixture(tmp_path: Path) -> tuple[dict, Path, Path]:
    manifest = _level_a_fixture()
    report = tmp_path / "report.json"
    config = tmp_path / "config.sanitized.json"
    lock = tmp_path / "dependencies.lock"
    db = tmp_path / "market.db"
    strategy = tmp_path / "strategy.md"
    feature = tmp_path / "feature.py"
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    model = model_dir / "sol.pkl"
    for path, payload in (
        (report, b"report"),
        (config, b"config"),
        (lock, b"lock"),
        (db, b"database"),
        (strategy, b"strategy"),
        (feature, b"feature"),
        (model, b"model"),
    ):
        path.write_bytes(payload)
    manifest.update(
        {
            "report_path": str(report),
            "report_sha256": sha256_file(report),
            "report_size_bytes": report.stat().st_size,
            "sanitized_config_path": str(config),
            "config_sha256": sha256_file(config),
            "dependency_lock_file": str(lock),
            "dependency_lock_hash": sha256_file(lock),
            "market_db_sha256": sha256_file(db),
            "market_db_size_bytes": db.stat().st_size,
            "market_db_metadata": {"status": "ok", "path": str(db)},
            "strategy_spec_sha256": sha256_file(strategy),
            "feature_artifacts": [
                {"path": str(feature), "sha256": sha256_file(feature), "size_bytes": feature.stat().st_size}
            ],
            "model_artifacts": [
                {"path": "sol.pkl", "sha256": sha256_file(model), "size_bytes": model.stat().st_size}
            ],
        }
    )
    return manifest, strategy, model_dir


def test_fully_populated_manifest_can_be_certified_only_after_rehash(tmp_path: Path) -> None:
    manifest, strategy, model_dir = _materialize_level_a_fixture(tmp_path)
    assessment = assess_reproducibility(manifest)
    assert assessment == {"level_a_eligible": True, "classification": "A_CANONICAL", "missing": []}
    certified = certify_level_a(
        manifest,
        repo_root=tmp_path,
        strategy_spec_path=strategy,
        model_dir=model_dir,
    )
    assert certified["reproducibility_classification"] == "A_CANONICAL"
    assert certified["artifact_status"] == "canonical"
    assert manifest["reproducibility_classification"] == "UNCLASSIFIED"


def test_level_a_certification_rejects_tampered_evidence(tmp_path: Path) -> None:
    manifest, strategy, model_dir = _materialize_level_a_fixture(tmp_path)
    Path(manifest["report_path"]).write_bytes(b"tampered")
    with pytest.raises(LevelAEligibilityError) as exc:
        certify_level_a(
            manifest,
            repo_root=tmp_path,
            strategy_spec_path=strategy,
            model_dir=model_dir,
        )
    assert "evidence_hash_mismatch:report" in exc.value.missing


def test_level_a_certification_requires_verification_context() -> None:
    manifest = _level_a_fixture()
    with pytest.raises(LevelAEligibilityError) as exc:
        certify_level_a(manifest)
    assert "verification_context:repo_root" in exc.value.missing


def test_cli_certification_failure_does_not_write_a_manifest(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    output = tmp_path / "manifest.json"
    report.write_bytes(b"{}")
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools" / "build_replay_manifest.py"),
            "--repo-root",
            str(tmp_path),
            "--report",
            str(report),
            "--output",
            str(output),
            "--certify-level-a",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert not output.exists()
    error = json.loads(result.stderr)
    assert error["level_a_eligible"] is False
    assert error["missing"]
    assert "git_commit_sha" in error["missing"]


def test_feature_inventory_is_sorted_and_hashes_explicit_files(tmp_path: Path) -> None:
    (tmp_path / "b.py").write_text("b", encoding="utf-8")
    (tmp_path / "a.py").write_text("a", encoding="utf-8")
    inventory = collect_file_inventory(tmp_path, ["b.py", "a.py"])
    assert [item["path"] for item in inventory] == ["a.py", "b.py"]
    assert all(len(item["sha256"]) == 64 for item in inventory)


def _write_run_evidence(path: Path, report: bytes, model_usage: bytes) -> None:
    path.mkdir()
    (path / "report.json").write_bytes(report)
    (path / "model-usage.json").write_bytes(model_usage)
    for name in ("feature-inventory.json", "runtime.json", "data-metadata.json"):
        (path / name).write_bytes(b"{}")


def test_canonical_run_comparison_detects_report_byte_divergence(tmp_path: Path) -> None:
    _write_run_evidence(tmp_path / "a", b"report-a", b"models")
    _write_run_evidence(tmp_path / "b", b"report-b", b"models")
    result = compare_canonical_runs(tmp_path / "a", tmp_path / "b")
    assert result["report"]["byte_identical"] is False
    assert result["all_evidence_identical"] is False


def test_canonical_run_comparison_detects_model_usage_divergence(tmp_path: Path) -> None:
    _write_run_evidence(tmp_path / "a", b"report", b"models-a")
    _write_run_evidence(tmp_path / "b", b"report", b"models-b")
    result = compare_canonical_runs(tmp_path / "a", tmp_path / "b")
    assert result["report"]["byte_identical"] is True
    assert result["model_hashes_equal"] is False
    assert result["all_evidence_identical"] is False


def test_model_usage_trace_is_deterministic(tmp_path: Path) -> None:
    from live_trading import sol_model

    original_model_dir = sol_model.MODEL_DIR
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    model_path = model_dir / "sol_model.pkl"
    model_path.write_bytes(b"model-bytes")
    artifact = {
        "as_of": "2026-01-01T00:00:00+00:00",
        "threshold": 0.6,
        "features": ["rng72"],
        "validation_cum": 0.1,
    }
    trace = tmp_path / "model-usage.json"
    sol_model.configure_replay_provenance(model_dir=str(model_dir), provenance_path=str(trace))
    sol_model._record_model_usage("evaluated", str(model_path), artifact)
    sol_model.write_model_usage_trace()
    first = trace.read_bytes()
    sol_model.configure_replay_provenance(model_dir=str(model_dir), provenance_path=str(trace))
    sol_model._record_model_usage("evaluated", str(model_path), artifact)
    sol_model.write_model_usage_trace()
    assert trace.read_bytes() == first
    sol_model.configure_replay_provenance(model_dir=original_model_dir, provenance_path=None)


def test_data_quality_missing_tables_is_explicit(tmp_path: Path) -> None:
    db = tmp_path / "market.db"
    with sqlite3.connect(db):
        pass
    result = build_data_quality(
        db,
        replay_start="2026-01-01",
        replay_end="2026-01-02",
    )
    assert result["status"] == "fail"
    assert {row["status"] for row in result["tables"]} == {"missing"}


def test_failed_sol_model_invocation_has_deterministic_trace_evidence(tmp_path: Path) -> None:
    from live_trading import sol_model

    original_model_dir = sol_model.MODEL_DIR
    trace_path = tmp_path / "model-usage.json"
    sol_model.configure_replay_provenance(
        model_dir=str(tmp_path / "models"), provenance_path=str(trace_path)
    )
    sol_model.set_scheduled_sol_decision_count(1)
    try:
        with patch("live_trading.sol_model.load_sol_model", side_effect=ValueError("local path")):
            result = sol_model.sol_signal({"decision_time": "2026-01-01T00:00:00+00:00"})
        sol_model.write_model_usage_trace()
        trace = json.loads(trace_path.read_text(encoding="utf-8"))
    finally:
        sol_model.configure_replay_provenance(model_dir=original_model_dir, provenance_path=None)
    assert result["deploy"] is False
    assert trace["invocation_count"] == 1
    assert trace["outcome_counts"]["failed"] == 1
    failed = [record for record in trace["records"] if record["outcome"] == "failed"][0]
    assert failed["failure_stage"] == "model_load_or_generate"
    assert failed["exception_type"] == "ValueError"
    assert failed["reason"] == "sol_signal_failed:ValueError"


def test_empty_success_records_cannot_claim_no_model_usage() -> None:
    trace = {
        "tracing_enabled": True,
        "scheduled_decision_count": 1,
        "invocation_count": 1,
        "outcome_counts": {"invoked": 1, "generated": 0, "loaded": 0, "evaluated": 0, "failed": 0},
        "records": [{"sequence": 1, "outcome": "invoked"}],
    }
    with pytest.raises(ValueError, match="model_usage_incomplete"):
        resolve_model_usage(trace)


def test_model_invocation_failure_blocks_canonical_usage_resolution() -> None:
    trace = {
        "tracing_enabled": True,
        "scheduled_decision_count": 1,
        "invocation_count": 1,
        "outcome_counts": {"invoked": 1, "generated": 0, "loaded": 0, "evaluated": 0, "failed": 1},
        "records": [],
    }
    with pytest.raises(ValueError, match="model_invocation_failed"):
        resolve_model_usage(trace)


def test_explicit_zero_invocation_evidence_allows_no_model_usage() -> None:
    mode, artifacts, evidence = resolve_model_usage(
        {
            "tracing_enabled": True,
            "scheduled_decision_count": 0,
            "invocation_count": 0,
            "outcome_counts": {"invoked": 0, "generated": 0, "loaded": 0, "evaluated": 0, "failed": 0},
            "records": [],
        }
    )
    assert mode == "none"
    assert artifacts == []
    assert evidence["scheduled_sol_decisions"] == 0


def _write_model_loader_sentinel_db(path: Path) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE candles (ts_utc INTEGER, open REAL, high REAL, low REAL, close REAL, market TEXT, symbol TEXT, timeframe TEXT)"
        )
        connection.execute(
            "INSERT INTO candles VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (1700000000000, 101.0, 102.0, 100.0, 101.5, "perp", "BTCUSDT", "1m"),
        )
        connection.execute(
            "CREATE TABLE funding (funding_time INTEGER, funding_rate REAL, symbol TEXT)"
        )
        connection.execute(
            "INSERT INTO funding VALUES (?, ?, ?)",
            (1700000000000, 0.001, "BTCUSDT"),
        )
        connection.execute("CREATE TABLE dvol (ts_utc INTEGER, close REAL, currency TEXT)")
        connection.execute(
            "INSERT INTO dvol VALUES (?, ?, ?)",
            (1700000000000, 55.0, "ETH"),
        )
        connection.execute(
            """
            CREATE TABLE binance_futures_klines (
                open_time INTEGER, open REAL, high REAL, low REAL, close REAL,
                volume REAL, quote_volume REAL, count INTEGER,
                taker_buy_volume REAL, taker_buy_quote_volume REAL, symbol TEXT
            )
            """
        )
        connection.execute(
            "INSERT INTO binance_futures_klines VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (1700000000000, 101.0, 102.0, 100.0, 101.5, 10.0, 1015.0, 7, 6.0, 609.0, "BTCUSDT"),
        )


def _sol_db_modules():
    import backtest_calm_ml
    import backtest_calm_ml_funding
    import backtest_eth_dvol_features_auc
    import backtest_taker_features_auc

    return (
        backtest_calm_ml,
        backtest_calm_ml_funding,
        backtest_eth_dvol_features_auc,
        backtest_taker_features_auc,
    )


def test_configure_replay_provenance_binds_all_sol_loader_databases(tmp_path: Path) -> None:
    from live_trading import sol_model

    db_path = tmp_path / "sentinel.db"
    _write_model_loader_sentinel_db(db_path)
    modules = _sol_db_modules()
    original_db = {module: module.DB for module in modules}
    original_model_dir = sol_model.MODEL_DIR
    try:
        sol_model.configure_replay_provenance(
            model_dir=str(tmp_path / "models"),
            provenance_path=str(tmp_path / "model-usage.json"),
            dataset_cache_dir=str(tmp_path / "dataset-cache"),
            market_db_path=str(db_path),
        )
        resolved = str(db_path.resolve())
        assert all(module.DB == resolved for module in modules)
    finally:
        for module, value in original_db.items():
            module.DB = value
        sol_model.configure_replay_provenance(
            model_dir=original_model_dir,
            provenance_path=None,
        )


def test_configure_replay_provenance_missing_market_db_fails_closed(tmp_path: Path) -> None:
    from live_trading import sol_model

    missing = tmp_path / "does-not-exist.db"
    with pytest.raises(FileNotFoundError):
        sol_model.configure_replay_provenance(market_db_path=str(missing))
    assert not missing.exists()


def test_bound_market_db_is_used_by_all_sol_loaders_not_default_db(tmp_path: Path) -> None:
    from live_trading import sol_model

    db_path = tmp_path / "sentinel.db"
    _write_model_loader_sentinel_db(db_path)
    modules = _sol_db_modules()
    original_db = {module: module.DB for module in modules}
    original_model_dir = sol_model.MODEL_DIR
    missing_default = str((tmp_path / "missing-default.db").resolve())
    try:
        for module in modules:
            module.DB = missing_default
        sol_model.configure_replay_provenance(
            model_dir=str(tmp_path / "models"),
            provenance_path=str(tmp_path / "model-usage.json"),
            dataset_cache_dir=str(tmp_path / "dataset-cache"),
            market_db_path=str(db_path),
        )

        import backtest_calm_ml
        import backtest_calm_ml_funding
        import backtest_eth_dvol_features_auc
        import backtest_taker_features_auc

        one_minute = backtest_calm_ml.load_1m("BTCUSDT")
        funding = backtest_calm_ml_funding.load_funding_series("BTCUSDT")
        dvol = backtest_eth_dvol_features_auc.load_dvol("ETH")
        taker = backtest_taker_features_auc.load_taker_hourly("BTCUSDT")
        assert one_minute.iloc[0]["close"] == 101.5
        assert funding.iloc[0] == 0.001
        assert dvol.iloc[0] == 55.0
        assert taker.iloc[0]["taker_buy_volume"] == 6.0
    finally:
        for module, value in original_db.items():
            module.DB = value
        sol_model.configure_replay_provenance(
            model_dir=original_model_dir,
            provenance_path=None,
        )


def test_standalone_research_loader_defaults_remain_worktree_data_path() -> None:
    modules = _sol_db_modules()
    for module in modules:
        expected = os.path.join(module.ROOT, "data", "market.db")
        if module.__name__ == "backtest_calm_ml":
            assert module.DB == expected
        else:
            assert module.DB == expected


def test_replay_engine_forwards_market_db_when_provenance_is_enabled() -> None:
    from live_trading import replay_engine, sol_model

    args = SimpleNamespace(
        model_dir="models",
        provenance_trace="model-usage.json",
        dataset_cache_dir="dataset-cache",
        market_db="explicit-market.db",
    )
    with patch.object(sol_model, "configure_replay_provenance") as configure:
        replay_engine._configure_replay_provenance(args)
    configure.assert_called_once_with(
        model_dir="models",
        provenance_path="model-usage.json",
        dataset_cache_dir="dataset-cache",
        market_db_path="explicit-market.db",
    )


def test_replay_engine_does_not_enable_provenance_from_market_db_alone() -> None:
    from live_trading import replay_engine, sol_model

    args = SimpleNamespace(
        model_dir=None,
        provenance_trace=None,
        dataset_cache_dir=None,
        market_db="explicit-market.db",
    )
    with patch.object(sol_model, "configure_replay_provenance") as configure:
        replay_engine._configure_replay_provenance(args)
    configure.assert_not_called()


# --- dataset inputs: the input class that killed the canonical baseline --------
#
# What went wrong, precisely: `data_provenance_status` was derived from
# `market.db` alone, and `unknown_inputs` was the literal constant `[]`. So a
# manifest could declare complete data provenance while its own argv named a
# dataset cache whose contents were never recorded. The frozen canonical
# manifest did exactly that, and its numbers became unreproducible the moment
# that cache was gone. These tests pin the fix in both directions: the claim is
# now derived honestly, and the contradiction is refused.


def _healthy_market_db(path: Path) -> Path:
    """A database `collect_sqlite_metadata` reports as `ok`."""

    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE candles (ts_utc INTEGER, close REAL)")
        connection.execute("INSERT INTO candles VALUES (10, 2.5)")
        connection.commit()
    return path


def _schema_complete(manifest: dict) -> dict:
    """Add the required fields irrelevant to the rule under test.

    `validate_manifest_document` checks required fields before rules, so a
    partial fixture would fail for the wrong reason and prove nothing.
    """

    for field, value in (
        ("artifact_role", "canonical_replay_output"),
        ("accepted_by_spec", False),
        ("accepted_spec_commit", None),
        ("execution_engine", "MockExecution"),
        ("execution_profile", "legacy_mock_compatible"),
        ("execution_semantics_version", "1"),
        ("known_evidence", {}),
        ("notes", []),
        ("unknown_inputs", []),
    ):
        manifest.setdefault(field, value)
    return manifest


def test_dataset_cache_is_read_from_either_argv_form() -> None:
    assert dataset_cache_from_argv(
        ["python", "-m", "live_trading.replay_engine",
         "--dataset-cache-dir", "output/cache"]) == "output/cache"
    assert dataset_cache_from_argv(
        ["python", "-m", "live_trading.replay_engine",
         "--dataset-cache-dir=output/cache"]) == "output/cache"


def test_dataset_cache_absent_from_argv_is_not_invented() -> None:
    assert dataset_cache_from_argv(["python", "-m", "live_trading.replay_engine"]) is None
    assert dataset_cache_from_argv(None) is None
    assert dataset_cache_from_argv(["--dataset-cache-dir"]) is None


def test_collect_dataset_inputs_binds_every_file(tmp_path: Path) -> None:
    cache = tmp_path / "dataset-cache"
    cache.mkdir()
    (cache / "ETHUSDT.pkl").write_bytes(b"eth")
    (cache / "BTCUSDT.pkl").write_bytes(b"btc")

    records, unknown = collect_dataset_inputs(tmp_path, cache)

    assert unknown == []
    assert [item["path"] for item in records] == [
        "dataset-cache/BTCUSDT.pkl",
        "dataset-cache/ETHUSDT.pkl",
    ]
    assert records[0]["sha256"] == sha256_file(cache / "BTCUSDT.pkl")
    assert records[0]["size_bytes"] == 3


def test_a_missing_cache_is_an_unknown_input_not_an_omission(tmp_path: Path) -> None:
    """The canonical case: the cache is named, and no longer exists to be bound."""
    records, unknown = collect_dataset_inputs(tmp_path, tmp_path / "gone")

    assert records == []
    assert len(unknown) == 1
    assert "gone" in unknown[0]
    assert "no longer present" in unknown[0]


def test_build_manifest_binds_the_cache_named_by_its_own_command(tmp_path: Path) -> None:
    cache = tmp_path / "dataset-cache"
    cache.mkdir()
    (cache / "ETHUSDT.pkl").write_bytes(b"eth")
    report = tmp_path / "report.json"
    report.write_bytes(b"{}")

    manifest = build_manifest(
        repo_root=tmp_path,
        report_path=report,
        command=["python", "-m", "live_trading.replay_engine",
                 "--dataset-cache-dir", "dataset-cache"],
    )

    assert manifest["unknown_inputs"] == []
    assert manifest["known_evidence"]["dataset_cache_dir"] == "dataset-cache"
    assert [item["path"] for item in
            manifest["known_evidence"]["dataset_inputs"]] == [
        "dataset-cache/ETHUSDT.pkl"]


def test_build_manifest_refuses_to_claim_known_provenance_for_a_missing_cache(
    tmp_path: Path,
) -> None:
    """A healthy database is not enough to make data provenance 'known'."""
    report = tmp_path / "report.json"
    report.write_bytes(b"{}")
    db = _healthy_market_db(tmp_path / "market.db")

    bound = tmp_path / "dataset-cache"
    bound.mkdir()
    (bound / "ETHUSDT.pkl").write_bytes(b"eth")
    complete = build_manifest(
        repo_root=tmp_path,
        report_path=report,
        market_db_path=db,
        command=["python", "-m", "live_trading.replay_engine",
                 "--dataset-cache-dir", "dataset-cache"],
    )
    assert complete["data_provenance_status"] == "known"
    assert complete["unknown_inputs"] == []

    unbound = build_manifest(
        repo_root=tmp_path,
        report_path=report,
        market_db_path=db,
        command=["python", "-m", "live_trading.replay_engine",
                 "--dataset-cache-dir", "vanished-cache"],
    )
    assert unbound["unknown_inputs"] != []
    assert unbound["data_provenance_status"] == "partial"


def test_an_empty_but_present_cache_is_a_complete_answer(tmp_path: Path) -> None:
    """A recorded zero is not an omission, and must not read as one."""
    cache = tmp_path / "dataset-cache"
    cache.mkdir()
    report = tmp_path / "report.json"
    report.write_bytes(b"{}")

    manifest = build_manifest(
        repo_root=tmp_path,
        report_path=report,
        command=["python", "-m", "live_trading.replay_engine",
                 "--dataset-cache-dir", "dataset-cache"],
    )

    assert manifest["known_evidence"]["dataset_inputs"] == []
    assert manifest["unknown_inputs"] == []


def test_level_a_is_denied_when_a_named_cache_is_unbound() -> None:
    manifest = _level_a_fixture()
    manifest["argv"] = ["python", "-m", "live_trading.replay_engine",
                        "--dataset-cache-dir", "<shared-dataset-cache>"]

    assessment = assess_reproducibility(manifest)

    assert assessment["level_a_eligible"] is False
    assert "dataset_inputs" in assessment["missing"]


def test_validator_rejects_known_provenance_with_unknown_inputs() -> None:
    manifest = _schema_complete(_level_a_fixture())
    manifest["unknown_inputs"] = ["dataset_cache:gone"]

    with pytest.raises(ValueError, match="unknown_inputs is not empty"):
        validate_manifest_document(
            manifest, ROOT / "artifacts" / "replay" / "manifest.schema.json")


def test_validator_rejects_known_provenance_with_an_unbound_named_cache() -> None:
    manifest = _schema_complete(_level_a_fixture())
    manifest["argv"] = ["python", "-m", "live_trading.replay_engine",
                        "--dataset-cache-dir", "<shared-dataset-cache>"]

    with pytest.raises(ValueError, match="no dataset inputs are recorded"):
        validate_manifest_document(
            manifest, ROOT / "artifacts" / "replay" / "manifest.schema.json")


def test_validator_accepts_a_recorded_dataset_inventory() -> None:
    """The rule must be satisfiable, not merely strict."""
    manifest = _schema_complete(_level_a_fixture())
    manifest["argv"] = ["python", "-m", "live_trading.replay_engine",
                        "--dataset-cache-dir", "dataset-cache"]
    manifest["known_evidence"] = {
        "dataset_cache_dir": "dataset-cache",
        "dataset_inputs": [{"path": "dataset-cache/ETHUSDT.pkl",
                            "sha256": "e" * 64, "size_bytes": 3}],
    }

    validate_manifest_document(
        manifest, ROOT / "artifacts" / "replay" / "manifest.schema.json")


def test_the_frozen_canonical_manifest_fails_the_completeness_invariant() -> None:
    """The finding, as a regression test.

    The frozen artifact cannot be edited -- it is protected evidence, and that is
    the whole point. So the defect is recorded by asserting that today's rules
    reject it: it claims `data_provenance_status: "known"` with
    `unknown_inputs: []` while its own argv names a dataset cache it never bound.
    If someone later "fixes" the manifest, this test fails and forces the change
    to be a deliberate, documented decision rather than a quiet edit.
    """
    manifest_path = ROOT / "artifacts" / "replay" / "canonical-2026-08-29" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["data_provenance_status"] == "known"
    assert manifest["unknown_inputs"] == []
    assert manifest["reproducibility_classification"] == "A_CANONICAL"
    # ... and yet:
    assert dataset_cache_from_argv(manifest["argv"]) == "<shared-dataset-cache>"

    assessment = assess_reproducibility(manifest)
    assert assessment["level_a_eligible"] is False
    assert "dataset_inputs" in assessment["missing"]

    with pytest.raises(ValueError, match="no dataset inputs are recorded"):
        validate_manifest_document(
            manifest, ROOT / "artifacts" / "replay" / "manifest.schema.json")