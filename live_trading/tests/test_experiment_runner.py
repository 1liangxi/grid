from __future__ import annotations

import copy
import hashlib
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from tools.experiment_provenance import (
    build_config_identity,
    build_experiment_manifest,
    compute_intent_identity,
    compute_manifest_identity,
)
from tools.experiment_runner import (
    ExperimentRunnerError,
    build_environment_identity,
    build_execution_identity,
    build_replay_argv,
    run_experiment,
)
import tools.experiment_runner as experiment_runner_module
from tools.replay_provenance import canonical_json_bytes, sha256_file


BASE_REPO_SHA = "9573115319bbaccfe9e4eb1e21e90c566d3ea578"
BASE_TREE_SHA = "e11a595650be1021676fea3e87f50a4a03413c51"
DIGEST = "c" * 64
START = "2026-01-01"
END = "2026-01-02"
PLANNED_TIMESTAMP = "2026-08-29T12:34:56Z"
COMPLETION_TIMESTAMP = "2026-08-29T12:34:57Z"


def _write_inputs(
    tmp_path: Path,
    *,
    config_change: bool = True,
) -> tuple[Path, Path, Path, Path]:
    baseline_config_path = tmp_path / "baseline-config.json"
    config_path = tmp_path / "experiment-config.json"
    baseline_config = {
        "capital": {"initial_total_usd": 400},
        "fees": {"maker": 0.001, "taker": 0.002},
        "risk_budget": {"grid_max_stress_loss_pct": 0.20},
        "symbols": {"BTC": {"sodex_symbol": "BTC-USD"}},
    }
    experiment_config = copy.deepcopy(baseline_config)
    if config_change:
        experiment_config["risk_budget"]["grid_max_stress_loss_pct"] = 0.15
    baseline_config_path.write_text(json.dumps(baseline_config), encoding="utf-8")
    config_path.write_text(json.dumps(experiment_config), encoding="utf-8")
    market_db_path = tmp_path / "synthetic-market.db"
    market_db_path.write_bytes(b"synthetic market input")
    return baseline_config_path, config_path, market_db_path, tmp_path / "run"


def _planned_manifest(
    config_path: Path,
    market_db_path: Path,
    *,
    execution_identity: dict[str, str],
    changed_variable: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    changed_variable = changed_variable or [
        {
            "scope": "config",
            "locator": "risk_budget.grid_max_stress_loss_pct",
            "baseline_value": 0.20,
            "experiment_value": 0.15,
        }
    ]
    return build_experiment_manifest(
        experiment_id="runner-test",
        base_repo_sha=BASE_REPO_SHA,
        base_tree_identity=BASE_TREE_SHA,
        data_sha256=sha256_file(market_db_path),
        config_identity=build_config_identity(config),
        hypothesis="A synthetic replay completes without errors.",
        changed_variable=changed_variable,
        expected_effect={
            "metric": "final_equity",
            "direction": "increase",
            "description": "Synthetic output should report a successful run.",
            "attribution": "SINGLE_VARIABLE_EFFECT",
        },
        execution_semantics_or_adapter_identity=execution_identity,
        determinism_policy={"mode": "DETERMINISTIC_NO_RNG", "ordering": "canonical"},
        seed=None,
        generation_timestamp=PLANNED_TIMESTAMP,
        environment_identity=build_environment_identity(dependency_lock_path=None),
    )


def _identity_args() -> dict[str, object]:
    return {
        "start": START,
        "end": END,
        "execution_profile": "default_mock",
        "legacy_live": False,
        "disable_grid": [],
        "no_grid_preempt_trend": False,
        "no_grid_preempt_trend_for": [],
    }


@pytest.fixture(autouse=True)
def _mock_clean_execution_worktree(monkeypatch: pytest.MonkeyPatch) -> None:
    def git_output(*args: str) -> str:
        if args == ("rev-parse", "HEAD"):
            return BASE_REPO_SHA
        if args == ("rev-parse", "HEAD^{tree}"):
            return BASE_TREE_SHA
        if args == ("status", "--porcelain=v1", "--untracked-files=all"):
            return ""
        raise AssertionError(f"unexpected git query: {args}")

    monkeypatch.setattr(experiment_runner_module, "_git_output", git_output)


def test_happy_lifecycle_persists_intent_before_replay_and_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import inspect

    assert "executor" not in inspect.signature(run_experiment).parameters
    baseline_config_path, config_path, market_db_path, run_dir = _write_inputs(tmp_path)
    identity_args = _identity_args()
    planned = _planned_manifest(
        config_path,
        market_db_path,
        execution_identity=build_execution_identity(**identity_args),
    )
    planned_path = run_dir / "manifest.planned.json"
    completed_path = run_dir / "manifest.completed.json"
    executor = Mock()
    calls: list[list[str]] = []

    def execute(argv: list[str]) -> subprocess.CompletedProcess[str]:
        executor_args = list(argv)
        calls.append(executor_args)
        assert json.loads(planned_path.read_text(encoding="utf-8"))["status"] == "PLANNED"
        call_number = len(calls)
        report_path = Path(executor_args[executor_args.index("--report-path") + 1])
        model_usage_path = Path(executor_args[executor_args.index("--provenance-trace") + 1])
        if call_number == 1:
            assert executor_args[executor_args.index("--config-path") + 1] == str(baseline_config_path.resolve())
            assert "--no-grid-preempt-trend-for" not in executor_args
            assert report_path == (run_dir / "baseline" / "report.json").resolve()
            assert model_usage_path == (run_dir / "baseline" / "model-usage.json").resolve()
        else:
            assert call_number == 2
            assert executor_args[executor_args.index("--config-path") + 1] == str(config_path.resolve())
            assert report_path == (run_dir / "report.json").resolve()
            assert model_usage_path == (run_dir / "model-usage.json").resolve()
        report_path.write_text(json.dumps({"errors": 0, "performance": {}}), encoding="utf-8")
        model_usage_path.write_text(json.dumps({"outcome_counts": {"failed": 0}}), encoding="utf-8")
        return subprocess.CompletedProcess(executor_args, 0, "", "")

    executor.side_effect = execute
    monkeypatch.setattr(experiment_runner_module, "_run_replay", executor)
    completed = run_experiment(
        planned,
        config_path=config_path,
        baseline_config_path=baseline_config_path,
        market_db_path=market_db_path,
        run_dir=run_dir,
        completion_timestamp=COMPLETION_TIMESTAMP,
        dependency_lock_path=None,
        **identity_args,
    )

    assert executor.call_count == 2
    baseline_argv, experiment_argv = calls
    assert baseline_argv[:3] == [baseline_argv[0], "-m", "live_trading.replay_engine"]
    assert baseline_argv[baseline_argv.index("--market-db") + 1] == str(market_db_path.resolve())
    assert experiment_argv[experiment_argv.index("--market-db") + 1] == str(market_db_path.resolve())
    run_root = run_dir.resolve()
    for argv in (baseline_argv, experiment_argv):
        for flag in ("--model-dir", "--dataset-cache-dir", "--provenance-trace"):
            assert Path(argv[argv.index(flag) + 1]).resolve().is_relative_to(run_root)
    assert planned_path.exists()
    assert completed_path.exists()
    assert completed["status"] == "COMPLETED"
    assert completed["intent_identity"] == planned["intent_identity"]
    assert not (run_dir / "model-reuse.json").exists()
    artifacts = completed["output_artifact_identity"]["artifacts"]
    assert {item["path"] for item in artifacts} == {
        "baseline/model-usage.json",
        "baseline/report.json",
        "model-usage.json",
        "report.json",
    }
    by_path = {item["path"]: item for item in artifacts}
    for logical_path in by_path:
        artifact_bytes = (run_dir / logical_path).read_bytes()
        assert by_path[logical_path]["sha256"] == hashlib.sha256(artifact_bytes).hexdigest()
        assert by_path[logical_path]["size_bytes"] == len(artifact_bytes)


def test_execution_only_selective_preemption_lifecycle_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline_config_path, config_path, market_db_path, run_dir = _write_inputs(
        tmp_path,
        config_change=False,
    )
    execution_args = {
        "start": START,
        "end": END,
        "no_grid_preempt_trend_for": ["ETH"],
    }
    planned = _planned_manifest(
        config_path,
        market_db_path,
        execution_identity=build_execution_identity(**execution_args),
        changed_variable=[
            {
                "scope": "execution",
                "locator": "no_grid_preempt_trend_for.ETH",
                "baseline_value": False,
                "experiment_value": True,
            }
        ],
    )
    planned_path = run_dir / "manifest.planned.json"
    executor = Mock()
    calls: list[list[str]] = []

    def execute(argv: list[str]) -> subprocess.CompletedProcess[str]:
        executor_args = list(argv)
        calls.append(executor_args)
        assert json.loads(planned_path.read_text(encoding="utf-8"))["status"] == "PLANNED"
        report_path = Path(executor_args[executor_args.index("--report-path") + 1])
        model_usage_path = Path(executor_args[executor_args.index("--provenance-trace") + 1])
        if len(calls) == 1:
            assert executor_args[executor_args.index("--config-path") + 1] == str(baseline_config_path.resolve())
            assert "--no-grid-preempt-trend-for" not in executor_args
            assert report_path == (run_dir / "baseline" / "report.json").resolve()
            assert model_usage_path == (run_dir / "baseline" / "model-usage.json").resolve()
        else:
            assert len(calls) == 2
            assert executor_args[executor_args.index("--config-path") + 1] == str(config_path.resolve())
            flag_index = executor_args.index("--no-grid-preempt-trend-for")
            assert executor_args[flag_index + 1] == "ETH"
            assert report_path == (run_dir / "report.json").resolve()
            assert model_usage_path == (run_dir / "model-usage.json").resolve()
        report_path.write_text(json.dumps({"errors": 0}), encoding="utf-8")
        model_usage_path.write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "tracing_enabled": True,
                    "scheduled_decision_count": 0,
                    "invocation_count": 0,
                    "outcome_counts": {
                        "invoked": 0,
                        "generated": 0,
                        "loaded": 0,
                        "evaluated": 0,
                        "failed": 0,
                    },
                    "records": [],
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(argv, 0, "", "")

    executor.side_effect = execute
    monkeypatch.setattr(experiment_runner_module, "_run_replay", executor)
    completed = run_experiment(
        planned,
        config_path=config_path,
        baseline_config_path=baseline_config_path,
        market_db_path=market_db_path,
        run_dir=run_dir,
        completion_timestamp=COMPLETION_TIMESTAMP,
        dependency_lock_path=None,
        **execution_args,
    )

    assert executor.call_count == 2
    assert completed["status"] == "COMPLETED"
    assert completed["intent_identity"] == planned["intent_identity"]
    assert (run_dir / "model-reuse.json").exists()
    assert json.loads((run_dir / "model-reuse.json").read_text(encoding="utf-8"))["mode"] == (
        "VERIFIED_PAIR_LOCAL"
    )
    assert {
        item["path"] for item in completed["output_artifact_identity"]["artifacts"]
    } == {
        "baseline/model-usage.json",
        "baseline/report.json",
        "model-reuse.json",
        "model-usage.json",
        "report.json",
    }


def _model_usage_trace(*records: dict[str, object], scheduled: int = 1) -> dict[str, object]:
    counts = {
        "invoked": scheduled,
        "generated": sum(record.get("outcome") == "generated" for record in records),
        "loaded": sum(record.get("outcome") == "loaded" for record in records),
        "evaluated": sum(record.get("outcome") == "evaluated" for record in records),
        "failed": sum(record.get("outcome") == "failed" for record in records),
    }
    return {
        "schema_version": "1.0",
        "tracing_enabled": True,
        "scheduled_decision_count": scheduled,
        "invocation_count": scheduled,
        "outcome_counts": counts,
        "records": list(records),
    }


def test_verified_pair_local_model_reuse_copies_only_trace_referenced_models(
    tmp_path: Path,
) -> None:
    baseline_models = tmp_path / "baseline-models"
    candidate_models = tmp_path / "candidate-models"
    baseline_models.mkdir()
    candidate_models.mkdir()
    source = baseline_models / "sol_model_2026.pkl"
    source.write_bytes(b"verified-model")
    model_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    record = {
        "model_path": "sol_model_2026.pkl",
        "as_of": "2026-01-01T00:00:00+00:00",
        "sha256": model_sha,
        "size_bytes": source.stat().st_size,
        "outcome": "generated",
    }
    baseline_trace = tmp_path / "baseline-model-usage.json"
    baseline_trace.write_text(
        json.dumps(_model_usage_trace(record, scheduled=1)),
        encoding="utf-8",
    )
    reuse_path = tmp_path / "model-reuse.json"

    entries = experiment_runner_module._prepare_verified_model_reuse(
        baseline_provenance_trace=baseline_trace,
        baseline_model_dir=baseline_models,
        candidate_model_dir=candidate_models,
        reuse_path=reuse_path,
    )

    assert entries == [
        {
            "logical_path": "sol_model_2026.pkl",
            "as_of": "2026-01-01T00:00:00+00:00",
            "sha256": model_sha,
            "size_bytes": len(b"verified-model"),
        }
    ]
    assert (candidate_models / "sol_model_2026.pkl").read_bytes() == source.read_bytes()
    assert json.loads(reuse_path.read_text(encoding="utf-8"))["mode"] == (
        "VERIFIED_PAIR_LOCAL"
    )


@pytest.mark.parametrize("mismatch", ["sha256", "size_bytes", "path"])
def test_verified_model_reuse_rejects_bad_baseline_trace(
    tmp_path: Path,
    mismatch: str,
) -> None:
    baseline_models = tmp_path / "baseline-models"
    candidate_models = tmp_path / "candidate-models"
    baseline_models.mkdir()
    candidate_models.mkdir()
    source = baseline_models / "sol_model.pkl"
    source.write_bytes(b"verified-model")
    record: dict[str, object] = {
        "model_path": "sol_model.pkl",
        "as_of": "2026-01-01T00:00:00+00:00",
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "size_bytes": source.stat().st_size,
        "outcome": "generated",
    }
    if mismatch == "sha256":
        record["sha256"] = "0" * 64
    elif mismatch == "size_bytes":
        record["size_bytes"] = source.stat().st_size + 1
    else:
        record["model_path"] = "../outside.pkl"
    baseline_trace = tmp_path / "baseline-model-usage.json"
    baseline_trace.write_text(
        json.dumps(_model_usage_trace(record, scheduled=1)),
        encoding="utf-8",
    )

    with pytest.raises(ExperimentRunnerError):
        experiment_runner_module._prepare_verified_model_reuse(
            baseline_provenance_trace=baseline_trace,
            baseline_model_dir=baseline_models,
            candidate_model_dir=candidate_models,
            reuse_path=tmp_path / "model-reuse.json",
        )


def test_verified_model_reuse_rejects_candidate_generation(
    tmp_path: Path,
) -> None:
    candidate_models = tmp_path / "candidate-models"
    candidate_models.mkdir()
    model = candidate_models / "sol_model.pkl"
    model.write_bytes(b"verified-model")
    model_sha = hashlib.sha256(model.read_bytes()).hexdigest()
    entry = {
        "logical_path": "sol_model.pkl",
        "as_of": "2026-01-01T00:00:00+00:00",
        "sha256": model_sha,
        "size_bytes": model.stat().st_size,
    }
    candidate_trace = tmp_path / "candidate-model-usage.json"
    candidate_trace.write_text(
        json.dumps(
            _model_usage_trace(
                {
                    "model_path": "sol_model.pkl",
                    "as_of": entry["as_of"],
                    "sha256": model_sha,
                    "size_bytes": model.stat().st_size,
                    "outcome": "generated",
                },
                scheduled=1,
            )
        ),
        encoding="utf-8",
    )

    with pytest.raises(ExperimentRunnerError):
        experiment_runner_module._validate_reused_candidate_model_usage(
            candidate_provenance_trace=candidate_trace,
            candidate_model_dir=candidate_models,
            source_entries=[entry],
        )


def test_shadow_gate_identity_argv_and_changed_variable_binding() -> None:
    baseline_identity = build_execution_identity(
        start=START,
        end=END,
        shadow_v1_eth_hold_gate=False,
    )
    experiment_identity = build_execution_identity(
        start=START,
        end=END,
        shadow_v1_eth_hold_gate=True,
    )
    assert baseline_identity["identity"] != experiment_identity["identity"]

    argv_common = {
        "config_path": "C:/tmp/experiment.json",
        "market_db_path": "C:/tmp/market.db",
        "report_path": "C:/tmp/report.json",
        "model_dir": "C:/tmp/models",
        "dataset_cache_dir": "C:/tmp/dataset-cache",
        "provenance_trace": "C:/tmp/model-usage.json",
        "start": START,
        "end": END,
    }
    baseline_argv = build_replay_argv(
        **argv_common,
        shadow_v1_eth_hold_gate=False,
    )
    experiment_argv = build_replay_argv(
        **argv_common,
        shadow_v1_eth_hold_gate=True,
    )
    assert "--shadow-v1-eth-hold-gate" not in baseline_argv
    assert experiment_argv.count("--shadow-v1-eth-hold-gate") == 1

    changed_variable = [
        {
            "scope": "execution",
            "locator": "shadow_v1_eth_hold_gate",
            "baseline_value": False,
            "experiment_value": True,
        }
    ]
    experiment_runner_module._validate_execution_changed_variable_binding(
        [],
        changed_variable,
        actual_shadow_v1_eth_hold_gate=True,
    )


def test_execution_stress_profile_is_bound_and_explicitly_argv_selected() -> None:
    none_identity = build_execution_identity(
        start=START,
        end=END,
        execution_profile="legacy_mock_compatible",
        execution_stress_profile="none",
    )
    severe_identity = build_execution_identity(
        start=START,
        end=END,
        execution_profile="legacy_mock_compatible",
        execution_stress_profile="severe_combined",
    )
    assert none_identity["identity"] != severe_identity["identity"]
    argv_common = {
        "config_path": "C:/tmp/experiment.json",
        "market_db_path": "C:/tmp/market.db",
        "report_path": "C:/tmp/report.json",
        "model_dir": "C:/tmp/models",
        "dataset_cache_dir": "C:/tmp/dataset-cache",
        "provenance_trace": "C:/tmp/model-usage.json",
        "start": START,
        "end": END,
        "execution_profile": "legacy_mock_compatible",
    }
    none_argv = build_replay_argv(**argv_common, execution_stress_profile="none")
    severe_argv = build_replay_argv(
        **argv_common,
        execution_stress_profile="severe_combined",
    )
    assert "--execution-stress-profile" not in none_argv
    assert severe_argv[severe_argv.index("--execution-stress-profile") + 1] == "severe_combined"
    with pytest.raises(ExperimentRunnerError):
        build_execution_identity(
            start=START,
            end=END,
            execution_profile="default_mock",
            execution_stress_profile="severe_combined",
        )


@pytest.mark.parametrize(
    "actual_shadow_v1_eth_hold_gate,changed_variables",
    [
        (True, []),
        (
            False,
            [
                {
                    "scope": "execution",
                    "locator": "shadow_v1_eth_hold_gate",
                    "baseline_value": False,
                    "experiment_value": True,
                }
            ],
        ),
    ],
)
def test_shadow_gate_binding_rejects_undeclared_or_unapplied_true(
    actual_shadow_v1_eth_hold_gate: bool,
    changed_variables: list[dict[str, object]],
) -> None:
    with pytest.raises(ExperimentRunnerError):
        experiment_runner_module._validate_execution_changed_variable_binding(
            [],
            changed_variables,
            actual_shadow_v1_eth_hold_gate=actual_shadow_v1_eth_hold_gate,
        )


@pytest.mark.parametrize(
    "mismatch",
    [
        "repo",
        "tree",
        "data",
        "config",
        "execution",
        "environment",
        "seeded_determinism",
        "nondeterministic_seed",
    ],
)
def test_pre_execution_identity_mismatch_does_not_call_executor(
    tmp_path: Path, mismatch: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline_config_path, config_path, market_db_path, run_dir = _write_inputs(tmp_path)
    planned = _planned_manifest(
        config_path,
        market_db_path,
        execution_identity=build_execution_identity(start=START, end=END),
    )
    fake = copy.deepcopy(planned)
    if mismatch == "repo":
        fake["base_repo_sha"] = "f" * 40
    elif mismatch == "tree":
        fake["base_tree_identity"] = "f" * 40
    elif mismatch == "data":
        fake["data_sha256"] = "f" * 64
    elif mismatch == "config":
        fake["config_identity"] = {
            "format": "canonical-sanitized-json-v1",
            "sha256": "f" * 64,
        }
    elif mismatch == "execution":
        fake["execution_semantics_or_adapter_identity"] = {
            "name": "live_trading.replay_engine",
            "version": "cli-v1",
            "identity": "f" * 64,
        }
    else:
        if mismatch == "environment":
            fake["environment_identity"] = {
                **fake["environment_identity"],
                "toolchain_identity": "different-runner",
            }
        elif mismatch == "seeded_determinism":
            fake["determinism_policy"] = {
                "mode": "SEEDED_DETERMINISTIC",
                "ordering": "canonical",
            }
            fake["seed"] = 42
        else:
            fake["determinism_policy"] = {
                "mode": "NONDETERMINISTIC_DECLARED",
                "ordering": "canonical",
            }
            fake["seed"] = 42
    fake["intent_identity"] = compute_intent_identity(fake)
    fake["manifest_identity"] = compute_manifest_identity(fake)
    executor = Mock()
    monkeypatch.setattr(experiment_runner_module, "_run_replay", executor)

    with pytest.raises(ExperimentRunnerError):
        run_experiment(
            fake,
            config_path=config_path,
            baseline_config_path=baseline_config_path,
            market_db_path=market_db_path,
            run_dir=run_dir,
            start=START,
            end=END,
            completion_timestamp=COMPLETION_TIMESTAMP,
            dependency_lock_path=None,
        )

    executor.assert_not_called()
    assert not (run_dir / "manifest.planned.json").exists()


@pytest.mark.parametrize(
    "binding_case",
    [
        "undeclared_extra_change",
        "baseline_value_mismatch",
        "experiment_value_mismatch",
        "unsupported_scope",
        "missing_locator",
        "non_scalar_object_change",
    ],
)
def test_config_changed_variable_binding_rejects_unbound_changes(
    tmp_path: Path,
    binding_case: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline_config_path, config_path, market_db_path, run_dir = _write_inputs(tmp_path)
    planned = _planned_manifest(
        config_path,
        market_db_path,
        execution_identity=build_execution_identity(start=START, end=END),
    )
    fake = copy.deepcopy(planned)
    actual_config_path = config_path
    actual_baseline_config_path = baseline_config_path
    if binding_case == "undeclared_extra_change":
        experiment_config = json.loads(config_path.read_text(encoding="utf-8"))
        experiment_config["risk_budget"]["undeclared_extra"] = 0.5
        actual_config_path = tmp_path / "experiment-with-extra.json"
        actual_config_path.write_text(json.dumps(experiment_config), encoding="utf-8")
        fake["config_identity"] = build_config_identity(experiment_config)
    elif binding_case == "baseline_value_mismatch":
        fake["changed_variable"][0]["baseline_value"] = 0.25
    elif binding_case == "experiment_value_mismatch":
        fake["changed_variable"][0]["experiment_value"] = 0.10
    elif binding_case == "unsupported_scope":
        fake["changed_variable"][0]["scope"] = "strategy"
    elif binding_case == "missing_locator":
        fake["changed_variable"][0]["locator"] = "risk_budget.missing"
    else:
        baseline_config = json.loads(baseline_config_path.read_text(encoding="utf-8"))
        experiment_config = json.loads(config_path.read_text(encoding="utf-8"))
        baseline_config["risk_budget"]["second_limit"] = 1.0
        experiment_config["risk_budget"]["second_limit"] = 2.0
        actual_baseline_config_path = tmp_path / "baseline-object-config.json"
        actual_config_path = tmp_path / "experiment-object-config.json"
        actual_baseline_config_path.write_text(json.dumps(baseline_config), encoding="utf-8")
        actual_config_path.write_text(json.dumps(experiment_config), encoding="utf-8")
        fake["changed_variable"] = [
            {
                "scope": "config",
                "locator": "risk_budget",
                "baseline_value": baseline_config["risk_budget"],
                "experiment_value": experiment_config["risk_budget"],
            }
        ]
        fake["config_identity"] = build_config_identity(experiment_config)
    fake["intent_identity"] = compute_intent_identity(fake)
    fake["manifest_identity"] = compute_manifest_identity(fake)
    executor = Mock()
    monkeypatch.setattr(experiment_runner_module, "_run_replay", executor)

    with pytest.raises(ExperimentRunnerError):
        run_experiment(
            fake,
            config_path=actual_config_path,
            baseline_config_path=actual_baseline_config_path,
            market_db_path=market_db_path,
            run_dir=run_dir,
            start=START,
            end=END,
            completion_timestamp=COMPLETION_TIMESTAMP,
            dependency_lock_path=None,
        )

    executor.assert_not_called()
    assert not (run_dir / "manifest.planned.json").exists()


@pytest.mark.parametrize(
    "binding_case",
    [
        "undeclared_selective_change",
        "baseline_value_mismatch",
        "experiment_value_mismatch",
        "unsupported_execution_locator",
        "unsupported_scope",
        "execution_only_with_hidden_config_change",
        "unsupported_disable_grid",
        "unsupported_global_no_preempt",
    ],
)
def test_execution_changed_variable_binding_rejects_unbound_changes(
    tmp_path: Path,
    binding_case: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline_config_path, config_path, market_db_path, run_dir = _write_inputs(
        tmp_path,
        config_change=binding_case == "execution_only_with_hidden_config_change",
    )
    execution_args: dict[str, object] = {"start": START, "end": END}
    changed_variable: list[dict[str, object]] = [
        {
            "scope": "execution",
            "locator": "no_grid_preempt_trend_for.ETH",
            "baseline_value": False,
            "experiment_value": True,
        }
    ]
    if binding_case == "undeclared_selective_change":
        execution_args["no_grid_preempt_trend_for"] = ["BTC", "ETH"]
    elif binding_case == "baseline_value_mismatch":
        execution_args["no_grid_preempt_trend_for"] = ["ETH"]
        changed_variable[0]["baseline_value"] = True
        changed_variable[0]["experiment_value"] = False
    elif binding_case == "experiment_value_mismatch":
        changed_variable[0]["experiment_value"] = True
    elif binding_case == "unsupported_execution_locator":
        changed_variable[0]["locator"] = "no_grid_preempt_trend"
    elif binding_case == "unsupported_scope":
        changed_variable[0]["scope"] = "strategy"
    elif binding_case == "unsupported_disable_grid":
        execution_args["disable_grid"] = ["BTC"]
    elif binding_case == "unsupported_global_no_preempt":
        execution_args["no_grid_preempt_trend"] = True
        execution_args["no_grid_preempt_trend_for"] = ["ETH"]
    planned = _planned_manifest(
        config_path,
        market_db_path,
        execution_identity=build_execution_identity(**execution_args),
        changed_variable=changed_variable,
    )
    executor = Mock()
    monkeypatch.setattr(experiment_runner_module, "_run_replay", executor)

    with pytest.raises(ExperimentRunnerError):
        run_experiment(
            planned,
            config_path=config_path,
            baseline_config_path=baseline_config_path,
            market_db_path=market_db_path,
            run_dir=run_dir,
            completion_timestamp=COMPLETION_TIMESTAMP,
            dependency_lock_path=None,
            **execution_args,
        )

    executor.assert_not_called()
    assert not (run_dir / "manifest.planned.json").exists()


@pytest.mark.parametrize(
    "failure",
    [
        "baseline_nonzero",
        "baseline_report_errors",
        "baseline_model_errors",
        "experiment_nonzero",
    ],
)
def test_failed_replay_preserves_planned_and_never_writes_completed(
    tmp_path: Path, failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline_config_path, config_path, market_db_path, run_dir = _write_inputs(tmp_path)
    planned = _planned_manifest(
        config_path,
        market_db_path,
        execution_identity=build_execution_identity(start=START, end=END),
    )
    executor = Mock()
    calls: list[list[str]] = []

    def execute(argv: list[str]) -> subprocess.CompletedProcess[str]:
        executor_args = list(argv)
        calls.append(executor_args)
        planned_path = run_dir / "manifest.planned.json"
        assert json.loads(planned_path.read_text(encoding="utf-8"))["status"] == "PLANNED"
        is_baseline = len(calls) == 1
        if failure == "baseline_nonzero" and is_baseline:
            return subprocess.CompletedProcess(executor_args, 1, "", "")
        if failure == "experiment_nonzero" and not is_baseline:
            return subprocess.CompletedProcess(executor_args, 1, "", "")
        report_path = Path(executor_args[executor_args.index("--report-path") + 1])
        model_usage_path = Path(executor_args[executor_args.index("--provenance-trace") + 1])
        if failure == "baseline_report_errors" and is_baseline:
            report_path.write_text(json.dumps({"errors": 1}), encoding="utf-8")
            model_usage_path.write_text(json.dumps({"outcome_counts": {"failed": 0}}), encoding="utf-8")
            return subprocess.CompletedProcess(executor_args, 0, "", "")
        if failure == "baseline_model_errors" and is_baseline:
            report_path.write_text(json.dumps({"errors": 0}), encoding="utf-8")
            model_usage_path.write_text(json.dumps({"outcome_counts": {"failed": 1}}), encoding="utf-8")
            return subprocess.CompletedProcess(executor_args, 0, "", "")
        report_path.write_text(json.dumps({"errors": 0}), encoding="utf-8")
        model_usage_path.write_text(json.dumps({"outcome_counts": {"failed": 0}}), encoding="utf-8")
        return subprocess.CompletedProcess(executor_args, 0, "", "")

    executor.side_effect = execute
    monkeypatch.setattr(experiment_runner_module, "_run_replay", executor)
    with pytest.raises(ExperimentRunnerError):
        run_experiment(
            planned,
            config_path=config_path,
            baseline_config_path=baseline_config_path,
            market_db_path=market_db_path,
            run_dir=run_dir,
            start=START,
            end=END,
            completion_timestamp=COMPLETION_TIMESTAMP,
            dependency_lock_path=None,
        )

    assert executor.call_count == (1 if failure.startswith("baseline") else 2)
    assert (run_dir / "manifest.planned.json").exists()
    assert not (run_dir / "manifest.completed.json").exists()
