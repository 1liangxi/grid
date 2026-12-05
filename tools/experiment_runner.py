"""Minimal orchestration for planned, replayed, and completed experiments."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from copy import deepcopy
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tools.experiment_provenance import (
    build_config_identity,
    collect_output_artifact_identity,
    complete_experiment_manifest,
    validate_experiment_manifest,
)
from tools.replay_provenance import (
    canonical_json_bytes,
    collect_runtime_metadata,
    sanitize_config,
    sha256_file,
    write_canonical_json,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
REPLAY_MODULE = "live_trading.replay_engine"
EXECUTION_IDENTITY_VERSION = "cli-v1"
TOOLCHAIN_IDENTITY = "canonical-experiment-runner-v1"
COINS = {"BTC", "ETH", "SOL"}
SELECTIVE_PREEMPTION_LOCATORS = {
    f"no_grid_preempt_trend_for.{coin}" for coin in COINS
}
SHADOW_V1_ETH_HOLD_GATE_LOCATOR = "shadow_v1_eth_hold_gate"
EXECUTION_PROFILES = {None, "default_mock", "legacy_mock_compatible"}
EXECUTION_STRESS_PROFILES = {
    "none",
    "moderate_combined",
    "severe_combined",
    "market_only_severe",
    "stop_gap_only_severe",
    "partial_limit_only_severe",
    "margin_only_severe",
}


class ExperimentRunnerError(RuntimeError):
    """Raised when an experiment cannot safely reach COMPLETED."""


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _non_empty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ExperimentRunnerError(f"{field} must be a non-empty trimmed string")
    return value


def _normalize_coins(values: Sequence[str], field: str) -> list[str]:
    normalized = sorted({str(value).upper() for value in values})
    unknown = sorted(set(normalized) - COINS)
    if unknown:
        raise ExperimentRunnerError(f"{field} contains unsupported symbols: {', '.join(unknown)}")
    return normalized


def execution_identity_projection(
    *,
    start: str,
    end: str,
    execution_profile: str | None = None,
    legacy_live: bool = False,
    disable_grid: Sequence[str] = (),
    no_grid_preempt_trend: bool = False,
    no_grid_preempt_trend_for: Sequence[str] = (),
    shadow_v1_eth_hold_gate: bool = False,
    execution_stress_profile: str = "none",
) -> dict[str, Any]:
    """Return the canonical replay execution parameters bound by identity."""

    if execution_profile not in EXECUTION_PROFILES:
        raise ExperimentRunnerError("execution_profile is unsupported")
    if execution_stress_profile not in EXECUTION_STRESS_PROFILES:
        raise ExperimentRunnerError("execution_stress_profile is unsupported")
    if (
        execution_stress_profile != "none"
        and execution_profile != "legacy_mock_compatible"
    ):
        raise ExperimentRunnerError(
            "non-none execution stress requires legacy_mock_compatible execution_profile"
        )
    return {
        "module": REPLAY_MODULE,
        "start": _non_empty(start, "start"),
        "end": _non_empty(end, "end"),
        "execution_profile": execution_profile,
        "legacy_live": bool(legacy_live),
        "disable_grid": _normalize_coins(disable_grid, "disable_grid"),
        "no_grid_preempt_trend": bool(no_grid_preempt_trend),
        "no_grid_preempt_trend_for": _normalize_coins(
            no_grid_preempt_trend_for,
            "no_grid_preempt_trend_for",
        ),
        "shadow_v1_eth_hold_gate": bool(shadow_v1_eth_hold_gate),
        "execution_stress_profile": execution_stress_profile,
    }


def build_execution_identity(
    *,
    start: str,
    end: str,
    execution_profile: str | None = None,
    legacy_live: bool = False,
    disable_grid: Sequence[str] = (),
    no_grid_preempt_trend: bool = False,
    no_grid_preempt_trend_for: Sequence[str] = (),
    shadow_v1_eth_hold_gate: bool = False,
    execution_stress_profile: str = "none",
) -> dict[str, str]:
    """Build the manifest-shaped identity for one replay CLI invocation."""

    projection = execution_identity_projection(
        start=start,
        end=end,
        execution_profile=execution_profile,
        legacy_live=legacy_live,
        disable_grid=disable_grid,
        no_grid_preempt_trend=no_grid_preempt_trend,
        no_grid_preempt_trend_for=no_grid_preempt_trend_for,
        shadow_v1_eth_hold_gate=shadow_v1_eth_hold_gate,
        execution_stress_profile=execution_stress_profile,
    )
    return {
        "name": REPLAY_MODULE,
        "version": EXECUTION_IDENTITY_VERSION,
        "identity": _sha256_bytes(canonical_json_bytes(projection)),
    }


def build_environment_identity(
    *,
    dependency_lock_path: str | Path | None,
) -> dict[str, Any]:
    """Build the runtime identity with a fixed runner toolchain marker."""

    runtime = collect_runtime_metadata(dependency_lock_path)
    return {
        "python_version": runtime["python_version"],
        "platform": runtime["platform"],
        "dependency_lock_sha256": runtime["dependency_lock_sha256"],
        "toolchain_identity": TOOLCHAIN_IDENTITY,
    }


def build_replay_argv(
    *,
    config_path: str | Path,
    market_db_path: str | Path,
    report_path: str | Path,
    model_dir: str | Path,
    dataset_cache_dir: str | Path,
    provenance_trace: str | Path,
    start: str,
    end: str,
    execution_profile: str | None = None,
    legacy_live: bool = False,
    disable_grid: Sequence[str] = (),
    no_grid_preempt_trend: bool = False,
    no_grid_preempt_trend_for: Sequence[str] = (),
    shadow_v1_eth_hold_gate: bool = False,
    execution_stress_profile: str = "none",
) -> list[str]:
    """Build replay argv with every input and output path explicit."""

    projection = execution_identity_projection(
        start=start,
        end=end,
        execution_profile=execution_profile,
        legacy_live=legacy_live,
        disable_grid=disable_grid,
        no_grid_preempt_trend=no_grid_preempt_trend,
        no_grid_preempt_trend_for=no_grid_preempt_trend_for,
        shadow_v1_eth_hold_gate=shadow_v1_eth_hold_gate,
        execution_stress_profile=execution_stress_profile,
    )
    argv = [
        sys.executable,
        "-m",
        REPLAY_MODULE,
        "--start",
        projection["start"],
        "--end",
        projection["end"],
        "--config-path",
        str(Path(config_path).resolve()),
        "--market-db",
        str(Path(market_db_path).resolve()),
        "--report-path",
        str(Path(report_path).resolve()),
        "--model-dir",
        str(Path(model_dir).resolve()),
        "--dataset-cache-dir",
        str(Path(dataset_cache_dir).resolve()),
        "--provenance-trace",
        str(Path(provenance_trace).resolve()),
    ]
    if projection["execution_profile"] is not None:
        argv.extend(["--execution-profile", projection["execution_profile"]])
    if projection["legacy_live"]:
        argv.append("--legacy-live")
    for coin in projection["disable_grid"]:
        argv.extend(["--disable-grid", coin])
    if projection["no_grid_preempt_trend"]:
        argv.append("--no-grid-preempt-trend")
    for coin in projection["no_grid_preempt_trend_for"]:
        argv.extend(["--no-grid-preempt-trend-for", coin])
    if projection["shadow_v1_eth_hold_gate"]:
        argv.append("--shadow-v1-eth-hold-gate")
    if projection["execution_stress_profile"] != "none":
        argv.extend(["--execution-stress-profile", projection["execution_stress_profile"]])
    return argv


def _git_output(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise ExperimentRunnerError(f"git query failed: {' '.join(args)}")
    return result.stdout.strip()


def _assert_clean_worktree() -> None:
    status = _git_output("status", "--porcelain=v1", "--untracked-files=all")
    if status:
        raise ExperimentRunnerError("worktree must be clean before experiment execution")


def _assert_replay_determinism_supported(planned_manifest: Mapping[str, Any]) -> None:
    policy = planned_manifest["determinism_policy"]
    mode = policy["mode"]
    seed = planned_manifest["seed"]
    if mode == "SEEDED_DETERMINISTIC":
        raise ExperimentRunnerError(
            "SEEDED_DETERMINISTIC is unsupported because replay has no seed input"
        )
    if mode == "NONDETERMINISTIC_DECLARED" and seed is not None:
        raise ExperimentRunnerError(
            "NONDETERMINISTIC_DECLARED cannot bind a seed replay does not accept"
        )


def _assert_supported_replay_counterfactuals(
    *,
    disable_grid: Sequence[str],
    no_grid_preempt_trend: bool,
) -> None:
    if disable_grid:
        raise ExperimentRunnerError(
            "disable_grid counterfactuals are unsupported by the canonical experiment runner"
        )
    if no_grid_preempt_trend:
        raise ExperimentRunnerError(
            "global no_grid_preempt_trend is unsupported by the canonical experiment runner"
        )


def _run_replay(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _validate_replay_result(
    completed_process: subprocess.CompletedProcess[str],
    *,
    report_path: Path,
    provenance_trace: Path,
    side: str,
) -> None:
    if completed_process.returncode != 0:
        raise ExperimentRunnerError(
            f"{side} replay failed with return code {completed_process.returncode}"
        )
    if not report_path.is_file():
        raise ExperimentRunnerError(f"{side} replay completed without report.json")
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExperimentRunnerError(f"{side} replay report is not readable JSON") from exc
    if not isinstance(report, dict):
        raise ExperimentRunnerError(f"{side} replay report must be a JSON object")
    if report.get("errors") != 0:
        raise ExperimentRunnerError(f"{side} replay report contains errors")
    _read_model_usage_trace(provenance_trace, side=side)


def _read_model_usage_trace(path: Path, *, side: str) -> dict[str, Any]:
    if not path.is_file():
        raise ExperimentRunnerError(f"{side} replay completed without model-usage.json")
    try:
        model_usage = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExperimentRunnerError(f"{side} model usage trace is not readable JSON") from exc
    if not isinstance(model_usage, dict):
        raise ExperimentRunnerError(f"{side} model usage trace must be a JSON object")
    outcome_counts = model_usage.get("outcome_counts")
    if not isinstance(outcome_counts, dict) or outcome_counts.get("failed") != 0:
        raise ExperimentRunnerError(f"{side} model usage trace contains failed outcomes")
    return model_usage


def _trace_model_entries(
    model_usage: Mapping[str, Any],
    *,
    model_root: Path,
    side: str,
) -> list[dict[str, Any]]:
    records = model_usage.get("records")
    if not isinstance(records, list):
        raise ExperimentRunnerError(f"{side} model usage trace records must be a list")
    root = model_root.resolve()
    entries: dict[str, dict[str, Any]] = {}
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise ExperimentRunnerError(f"{side} model usage record {index} must be an object")
        logical_raw = record.get("model_path")
        if logical_raw is None:
            continue
        if not isinstance(logical_raw, str) or not logical_raw or Path(logical_raw).is_absolute():
            raise ExperimentRunnerError(f"{side} model usage record has an invalid model_path")
        logical_path = Path(logical_raw).as_posix()
        source = (root / Path(logical_raw)).resolve()
        if not source.is_relative_to(root):
            raise ExperimentRunnerError(f"{side} model usage model_path escapes model root")
        if not source.is_file():
            raise ExperimentRunnerError(f"{side} referenced model is missing: {logical_path}")
        as_of = record.get("as_of")
        trace_sha256 = record.get("sha256")
        trace_size = record.get("size_bytes")
        if not isinstance(as_of, str) or not as_of:
            raise ExperimentRunnerError(f"{side} referenced model is missing as_of")
        if not isinstance(trace_sha256, str) or not trace_sha256:
            raise ExperimentRunnerError(f"{side} referenced model is missing sha256")
        if not isinstance(trace_size, int) or trace_size < 0:
            raise ExperimentRunnerError(f"{side} referenced model has invalid size_bytes")
        actual_sha256 = sha256_file(source)
        actual_size = source.stat().st_size
        if trace_sha256 != actual_sha256 or trace_size != actual_size:
            raise ExperimentRunnerError(
                f"{side} referenced model SHA-256/size does not match actual bytes: {logical_path}"
            )
        entry = {
            "logical_path": logical_path,
            "as_of": as_of,
            "sha256": actual_sha256,
            "size_bytes": actual_size,
        }
        previous = entries.get(logical_path)
        if previous is not None and previous != entry:
            raise ExperimentRunnerError(f"{side} model trace metadata is inconsistent: {logical_path}")
        entries[logical_path] = entry
    return [entries[key] for key in sorted(entries)]


def _prepare_verified_model_reuse(
    *,
    baseline_provenance_trace: Path,
    baseline_model_dir: Path,
    candidate_model_dir: Path,
    reuse_path: Path,
) -> list[dict[str, Any]]:
    model_usage = _read_model_usage_trace(
        baseline_provenance_trace,
        side="baseline",
    )
    entries = _trace_model_entries(
        model_usage,
        model_root=baseline_model_dir,
        side="baseline",
    )
    baseline_root = baseline_model_dir.resolve()
    candidate_root = candidate_model_dir.resolve()
    for entry in entries:
        logical_path = Path(entry["logical_path"])
        source = (baseline_root / logical_path).resolve()
        destination = (candidate_root / logical_path).resolve()
        if not destination.is_relative_to(candidate_root):
            raise ExperimentRunnerError("candidate model destination escapes model root")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        if sha256_file(destination) != entry["sha256"] or destination.stat().st_size != entry["size_bytes"]:
            raise ExperimentRunnerError(
                f"copied candidate model SHA-256/size mismatch: {entry['logical_path']}"
            )
    reuse_evidence = {
        "schema_version": "1.0",
        "mode": "VERIFIED_PAIR_LOCAL",
        "baseline_model_usage_sha256": sha256_file(baseline_provenance_trace),
        "source_root": str(baseline_root),
        "destination_root": str(candidate_root),
        "entries": entries,
    }
    write_canonical_json(reuse_path, reuse_evidence)
    return entries


def _validate_reused_candidate_model_usage(
    *,
    candidate_provenance_trace: Path,
    candidate_model_dir: Path,
    source_entries: Sequence[Mapping[str, Any]],
) -> None:
    model_usage = _read_model_usage_trace(
        candidate_provenance_trace,
        side="candidate",
    )
    counts = model_usage.get("outcome_counts")
    scheduled = model_usage.get("scheduled_decision_count")
    if not isinstance(counts, Mapping) or not isinstance(scheduled, int):
        raise ExperimentRunnerError("candidate reused model trace lacks complete outcome counts")
    invoked = counts.get("invoked")
    if (
        counts.get("generated") != 0
        or counts.get("failed") != 0
        or counts.get("loaded") != invoked
        or counts.get("evaluated") != invoked
        or scheduled != invoked
    ):
        raise ExperimentRunnerError("candidate model reuse outcome counts are not fully verified")
    source_by_path = {str(entry["logical_path"]): entry for entry in source_entries}
    records = model_usage.get("records")
    if not isinstance(records, list):
        raise ExperimentRunnerError("candidate model usage trace records must be a list")
    root = candidate_model_dir.resolve()
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise ExperimentRunnerError(f"candidate model usage record {index} must be an object")
        if record.get("outcome") == "generated" or record.get("action") == "generated":
            raise ExperimentRunnerError("candidate generated a model during verified reuse")
        logical_raw = record.get("model_path")
        if logical_raw is None:
            continue
        if not isinstance(logical_raw, str) or not logical_raw or Path(logical_raw).is_absolute():
            raise ExperimentRunnerError("candidate model usage record has an invalid model_path")
        logical_path = Path(logical_raw).as_posix()
        expected = source_by_path.get(logical_path)
        if expected is None:
            raise ExperimentRunnerError(
                f"candidate referenced a model absent from verified baseline trace: {logical_path}"
            )
        model_path = (root / Path(logical_raw)).resolve()
        if not model_path.is_relative_to(root) or not model_path.is_file():
            raise ExperimentRunnerError(f"candidate referenced model is outside model root: {logical_path}")
        if (
            record.get("sha256") != expected["sha256"]
            or record.get("size_bytes") != expected["size_bytes"]
            or sha256_file(model_path) != expected["sha256"]
            or model_path.stat().st_size != expected["size_bytes"]
        ):
            raise ExperimentRunnerError(
                f"candidate model SHA-256/size does not match verified baseline: {logical_path}"
            )


def _load_explicit_config(config_path: Path) -> dict[str, Any]:
    resolved = config_path.resolve()
    if resolved == (REPO_ROOT / "live_config.json").resolve():
        raise ExperimentRunnerError("live_config.json is not an experiment config input")
    if not resolved.is_file():
        raise ExperimentRunnerError(f"config file is missing: {resolved}")
    try:
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExperimentRunnerError("config file is not readable JSON") from exc
    if not isinstance(value, dict):
        raise ExperimentRunnerError("experiment config must be a JSON object")
    return value


def _config_value_at_locator(config: Mapping[str, Any], locator: str) -> Any:
    parts = locator.split(".")
    if not locator or any(not part for part in parts):
        raise ExperimentRunnerError("config locator must be a non-empty dot-separated path")
    current: Any = config
    for part in parts:
        if not isinstance(current, Mapping) or part not in current:
            raise ExperimentRunnerError(f"config locator is missing: {locator}")
        current = current[part]
    return current


def _set_config_value_at_locator(config: dict[str, Any], locator: str, value: Any) -> None:
    parts = locator.split(".")
    if not locator or any(not part for part in parts):
        raise ExperimentRunnerError("config locator must be a non-empty dot-separated path")
    current: Any = config
    for part in parts[:-1]:
        if not isinstance(current, Mapping) or part not in current:
            raise ExperimentRunnerError(f"config locator is missing: {locator}")
        current = current[part]
    if not isinstance(current, dict) or parts[-1] not in current:
        raise ExperimentRunnerError(f"config locator is missing: {locator}")
    current[parts[-1]] = value


def _partition_changed_variables(
    changed_variables: Any,
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    if not isinstance(changed_variables, list) or not changed_variables:
        raise ExperimentRunnerError("changed_variable must be a non-empty list")
    config_changes: list[Mapping[str, Any]] = []
    execution_changes: list[Mapping[str, Any]] = []
    for index, entry in enumerate(changed_variables):
        if not isinstance(entry, Mapping):
            raise ExperimentRunnerError(f"changed_variable[{index}] must be an object")
        if entry.get("scope") == "config":
            config_changes.append(entry)
        elif entry.get("scope") == "execution":
            execution_changes.append(entry)
        else:
            raise ExperimentRunnerError(
                f"changed_variable[{index}] has unsupported scope"
            )
    return config_changes, execution_changes


def _validate_config_changed_variable_binding(
    baseline_config: Mapping[str, Any],
    experiment_config: Mapping[str, Any],
    changed_variables: Any,
) -> None:
    baseline = deepcopy(dict(baseline_config))
    for index, entry in enumerate(changed_variables):
        if not isinstance(entry, Mapping):
            raise ExperimentRunnerError(f"changed_variable[{index}] must be an object")
        locator = entry.get("locator")
        if not isinstance(locator, str) or not locator or any(not part for part in locator.split(".")):
            raise ExperimentRunnerError(
                f"changed_variable[{index}].locator must be a dot-separated object path"
            )
        actual_baseline = _config_value_at_locator(baseline_config, locator)
        actual_experiment = _config_value_at_locator(experiment_config, locator)
        if isinstance(actual_baseline, (Mapping, list)) or isinstance(actual_experiment, (Mapping, list)):
            raise ExperimentRunnerError(
                f"config locator must target a JSON scalar leaf: {locator}"
            )
        if canonical_json_bytes(actual_baseline) != canonical_json_bytes(entry["baseline_value"]):
            raise ExperimentRunnerError(
                f"baseline config value mismatch at locator: {locator}"
            )
        if canonical_json_bytes(actual_experiment) != canonical_json_bytes(entry["experiment_value"]):
            raise ExperimentRunnerError(
                f"experiment config value mismatch at locator: {locator}"
            )
        _set_config_value_at_locator(baseline, locator, entry["experiment_value"])
    if canonical_json_bytes(baseline) != canonical_json_bytes(experiment_config):
        raise ExperimentRunnerError(
            "experiment config contains an undeclared or incomplete config change"
        )


def _selective_preemption_projection(
    no_grid_preempt_trend_for: Sequence[str],
) -> dict[str, bool]:
    normalized = _normalize_coins(
        no_grid_preempt_trend_for,
        "no_grid_preempt_trend_for",
    )
    return {
        f"no_grid_preempt_trend_for.{coin}": coin in normalized
        for coin in sorted(COINS)
    }


def _validate_execution_changed_variable_binding(
    actual_no_grid_preempt_trend_for: Sequence[str],
    changed_variables: Sequence[Mapping[str, Any]],
    *,
    actual_shadow_v1_eth_hold_gate: bool = False,
) -> None:
    actual = _selective_preemption_projection(actual_no_grid_preempt_trend_for)
    actual[SHADOW_V1_ETH_HOLD_GATE_LOCATOR] = bool(actual_shadow_v1_eth_hold_gate)
    baseline = {locator: False for locator in sorted(SELECTIVE_PREEMPTION_LOCATORS)}
    baseline[SHADOW_V1_ETH_HOLD_GATE_LOCATOR] = False
    supported_locators = SELECTIVE_PREEMPTION_LOCATORS | {
        SHADOW_V1_ETH_HOLD_GATE_LOCATOR
    }
    for index, entry in enumerate(changed_variables):
        locator = entry.get("locator")
        if locator not in supported_locators:
            raise ExperimentRunnerError(
                f"changed_variable[{index}] has unsupported execution locator"
            )
        if entry.get("baseline_value") is not False:
            raise ExperimentRunnerError(
                f"execution baseline_value must be false at locator: {locator}"
            )
        experiment_value = entry.get("experiment_value")
        if not isinstance(experiment_value, bool):
            raise ExperimentRunnerError(
                f"execution experiment_value must be boolean at locator: {locator}"
            )
        if (
            locator == SHADOW_V1_ETH_HOLD_GATE_LOCATOR
            and experiment_value is not True
        ):
            raise ExperimentRunnerError(
                "shadow_v1_eth_hold_gate only supports false-to-true binding"
            )
        if actual[locator] != experiment_value:
            raise ExperimentRunnerError(
                f"execution value mismatch at locator: {locator}"
            )
        baseline[locator] = experiment_value
    if canonical_json_bytes(baseline) != canonical_json_bytes(actual):
        raise ExperimentRunnerError(
            "execution contains an undeclared or incomplete selective-preemption change"
        )


def _prepare_run_dir(run_dir: Path) -> None:
    resolved = run_dir.resolve()
    if resolved == REPO_ROOT or resolved.is_relative_to(REPO_ROOT):
        raise ExperimentRunnerError("run_dir must be outside the repository worktree")
    if resolved.exists():
        if not resolved.is_dir() or any(resolved.iterdir()):
            raise ExperimentRunnerError("run_dir must be absent or empty")
    else:
        resolved.mkdir(parents=True)


def run_experiment(
    planned_manifest: Mapping[str, Any],
    *,
    config_path: str | Path,
    baseline_config_path: str | Path,
    market_db_path: str | Path,
    run_dir: str | Path,
    start: str,
    end: str,
    completion_timestamp: str,
    dependency_lock_path: str | Path | None,
    execution_profile: str | None = None,
    legacy_live: bool = False,
    disable_grid: Sequence[str] = (),
    no_grid_preempt_trend: bool = False,
    no_grid_preempt_trend_for: Sequence[str] = (),
    shadow_v1_eth_hold_gate: bool = False,
    execution_stress_profile: str = "none",
) -> dict[str, Any]:
    """Run paired baseline and experiment replays with verified evidence."""

    validate_experiment_manifest(planned_manifest)
    _assert_replay_determinism_supported(planned_manifest)
    _assert_supported_replay_counterfactuals(
        disable_grid=disable_grid,
        no_grid_preempt_trend=no_grid_preempt_trend,
    )
    config = Path(config_path).resolve()
    baseline_config = Path(baseline_config_path).resolve()
    market_db = Path(market_db_path).resolve()
    run_root = Path(run_dir).resolve()
    baseline_root = run_root / "baseline"
    baseline_report_path = baseline_root / "report.json"
    baseline_model_dir = baseline_root / "models"
    baseline_dataset_cache_dir = baseline_root / "dataset-cache"
    baseline_provenance_trace = baseline_root / "model-usage.json"
    experiment_report_path = run_root / "report.json"
    experiment_model_dir = run_root / "models"
    experiment_dataset_cache_dir = run_root / "dataset-cache"
    experiment_provenance_trace = run_root / "model-usage.json"
    planned_path = run_root / "manifest.planned.json"
    completed_path = run_root / "manifest.completed.json"

    actual_head = _git_output("rev-parse", "HEAD")
    actual_tree = _git_output("rev-parse", "HEAD^{tree}")
    if actual_head != planned_manifest["base_repo_sha"]:
        raise ExperimentRunnerError("current HEAD does not match planned base_repo_sha")
    if actual_tree != planned_manifest["base_tree_identity"]:
        raise ExperimentRunnerError("current tree does not match planned base_tree_identity")
    _assert_clean_worktree()

    config_value = _load_explicit_config(config)
    baseline_config_value = _load_explicit_config(baseline_config)
    expected_config = planned_manifest["config_identity"]
    logical_path = expected_config.get("path") if isinstance(expected_config, Mapping) else None
    actual_config_identity = build_config_identity(config_value, logical_path=logical_path)
    if actual_config_identity != expected_config:
        raise ExperimentRunnerError("explicit config identity does not match planned manifest")
    sanitized_baseline_config = sanitize_config(baseline_config_value)
    sanitized_experiment_config = sanitize_config(config_value)
    config_changes, execution_changes = _partition_changed_variables(
        planned_manifest["changed_variable"]
    )
    if config_changes:
        _validate_config_changed_variable_binding(
            sanitized_baseline_config,
            sanitized_experiment_config,
            config_changes,
        )
    elif canonical_json_bytes(sanitized_baseline_config) != canonical_json_bytes(
        sanitized_experiment_config
    ):
        raise ExperimentRunnerError(
            "config changed without declared config changed_variable entries"
        )
    _validate_execution_changed_variable_binding(
        no_grid_preempt_trend_for,
        execution_changes,
        actual_shadow_v1_eth_hold_gate=shadow_v1_eth_hold_gate,
    )
    reuse_eligible = bool(not config_changes and execution_changes)

    if not market_db.is_file():
        raise ExperimentRunnerError(f"market DB file is missing: {market_db}")
    if sha256_file(market_db) != planned_manifest["data_sha256"]:
        raise ExperimentRunnerError("market DB SHA-256 does not match planned data_sha256")

    actual_environment_identity = build_environment_identity(
        dependency_lock_path=dependency_lock_path,
    )
    if actual_environment_identity != planned_manifest["environment_identity"]:
        raise ExperimentRunnerError(
            "runtime environment identity does not match planned manifest"
        )

    actual_execution_identity = build_execution_identity(
        start=start,
        end=end,
        execution_profile=execution_profile,
        legacy_live=legacy_live,
        disable_grid=disable_grid,
        no_grid_preempt_trend=no_grid_preempt_trend,
        no_grid_preempt_trend_for=no_grid_preempt_trend_for,
        shadow_v1_eth_hold_gate=shadow_v1_eth_hold_gate,
        execution_stress_profile=execution_stress_profile,
    )
    if actual_execution_identity != planned_manifest["execution_semantics_or_adapter_identity"]:
        raise ExperimentRunnerError(
            "replay parameters do not match planned execution identity"
        )

    _prepare_run_dir(run_root)
    baseline_root.mkdir()
    baseline_model_dir.mkdir()
    baseline_dataset_cache_dir.mkdir()
    experiment_model_dir.mkdir()
    experiment_dataset_cache_dir.mkdir()
    write_canonical_json(planned_path, planned_manifest)

    baseline_argv = build_replay_argv(
        config_path=baseline_config,
        market_db_path=market_db,
        report_path=baseline_report_path,
        model_dir=baseline_model_dir,
        dataset_cache_dir=baseline_dataset_cache_dir,
        provenance_trace=baseline_provenance_trace,
        start=start,
        end=end,
        execution_profile=execution_profile,
        legacy_live=legacy_live,
        disable_grid=[],
        no_grid_preempt_trend=False,
        no_grid_preempt_trend_for=[],
        shadow_v1_eth_hold_gate=False,
        execution_stress_profile=execution_stress_profile,
    )
    baseline_process = _run_replay(baseline_argv)
    _validate_replay_result(
        baseline_process,
        report_path=baseline_report_path,
        provenance_trace=baseline_provenance_trace,
        side="baseline",
    )

    model_reuse_path = run_root / "model-reuse.json"
    source_model_entries: list[dict[str, Any]] = []
    if reuse_eligible:
        source_model_entries = _prepare_verified_model_reuse(
            baseline_provenance_trace=baseline_provenance_trace,
            baseline_model_dir=baseline_model_dir,
            candidate_model_dir=experiment_model_dir,
            reuse_path=model_reuse_path,
        )

    experiment_argv = build_replay_argv(
        config_path=config,
        market_db_path=market_db,
        report_path=experiment_report_path,
        model_dir=experiment_model_dir,
        dataset_cache_dir=experiment_dataset_cache_dir,
        provenance_trace=experiment_provenance_trace,
        start=start,
        end=end,
        execution_profile=execution_profile,
        legacy_live=legacy_live,
        disable_grid=disable_grid,
        no_grid_preempt_trend=no_grid_preempt_trend,
        no_grid_preempt_trend_for=no_grid_preempt_trend_for,
        shadow_v1_eth_hold_gate=shadow_v1_eth_hold_gate,
        execution_stress_profile=execution_stress_profile,
    )
    experiment_process = _run_replay(experiment_argv)
    _validate_replay_result(
        experiment_process,
        report_path=experiment_report_path,
        provenance_trace=experiment_provenance_trace,
        side="experiment",
    )
    if reuse_eligible:
        _validate_reused_candidate_model_usage(
            candidate_provenance_trace=experiment_provenance_trace,
            candidate_model_dir=experiment_model_dir,
            source_entries=source_model_entries,
        )

    output_paths = [
        "baseline/report.json",
        "baseline/model-usage.json",
        "report.json",
        "model-usage.json",
    ]
    output_roles = {
        "baseline/report.json": "baseline_replay_report",
        "baseline/model-usage.json": "baseline_model_usage_trace",
        "report.json": "experiment_replay_report",
        "model-usage.json": "experiment_model_usage_trace",
    }
    if reuse_eligible:
        output_paths.append("model-reuse.json")
        output_roles["model-reuse.json"] = "verified_pair_local_model_reuse"
    output_identity = collect_output_artifact_identity(
        run_root,
        output_paths,
        roles=output_roles,
    )
    completed_manifest = complete_experiment_manifest(
        planned_manifest,
        output_identity,
        generation_timestamp=completion_timestamp,
        artifact_root=run_root,
    )
    write_canonical_json(completed_path, completed_manifest)
    return completed_manifest
