from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tools.experiment_provenance import (
    ATTRIBUTIONS,
    DETERMINISM_MODES,
    EXPECTED_EFFECT_DIRECTIONS,
    EXPERIMENT_TYPES,
    MAX_SEED,
    REQUIRED_FIELDS,
    SCHEMA_VERSION,
    STATUSES,
    build_config_identity,
    build_experiment_manifest,
    canonical_changed_variables,
    collect_output_artifact_identity,
    complete_experiment_manifest,
    compute_intent_identity,
    compute_manifest_identity,
    derive_experiment_type,
    validate_experiment_manifest,
)
from tools.replay_provenance import canonical_json_bytes, sanitize_config


BASE_REPO_SHA = "a" * 40
BASE_TREE_SHA = "b" * 40
DIGEST = "c" * 64
TIMESTAMP = "2026-08-29T12:34:56Z"


def _config_identity() -> dict[str, str]:
    return build_config_identity(
        {
            "strategy": {"step_size": 0.01},
            "api_key": "SYNTHETIC_TEST_SECRET",
        }
    )


def _environment() -> dict[str, str]:
    return {
        "python_version": "3.12.10",
        "platform": "test-runtime",
        "dependency_lock_sha256": DIGEST,
        "toolchain_identity": "stdlib-pytest-v1",
    }


def _variable(locator: str, baseline: object = 1, experiment: object = 2) -> dict[str, object]:
    return {
        "scope": "strategy",
        "locator": locator,
        "baseline_value": baseline,
        "experiment_value": experiment,
    }


def _effect(attribution: str) -> dict[str, str]:
    return {
        "metric": "final_equity",
        "direction": "increase",
        "description": "The metric is expected to increase.",
        "attribution": attribution,
    }


def _build(
    changed: list[dict[str, object]] | None = None,
    *,
    policy: dict[str, str] | None = None,
    seed: int | None = None,
    timestamp: str = TIMESTAMP,
) -> dict[str, object]:
    changed = changed or [_variable("grid.step_size")]
    attribution = (
        "SINGLE_VARIABLE_EFFECT" if len(changed) == 1 else "JOINT_EFFECT_ONLY"
    )
    return build_experiment_manifest(
        experiment_id="exp-p3-1b",
        base_repo_sha=BASE_REPO_SHA,
        base_tree_identity=BASE_TREE_SHA,
        data_sha256=DIGEST,
        config_identity=_config_identity(),
        hypothesis="A change in the selected setting improves the metric.",
        changed_variable=changed,
        expected_effect=_effect(attribution),
        execution_semantics_or_adapter_identity={
            "name": "synthetic-adapter",
            "version": "1",
            "identity": "adapter-v1",
        },
        determinism_policy=policy or {"mode": "DETERMINISTIC_NO_RNG", "ordering": "canonical"},
        seed=seed,
        generation_timestamp=timestamp,
        environment_identity=_environment(),
    )


def test_builder_only_exposes_planned_manifest_creation() -> None:
    import inspect

    parameters = inspect.signature(build_experiment_manifest).parameters
    assert "status" not in parameters
    assert "output_artifact_identity" not in parameters
    manifest = _build()
    assert manifest["status"] == "PLANNED"
    assert manifest["output_artifact_identity"] is None


def test_single_and_multi_variable_types_are_derived_and_validated() -> None:
    single = _build()
    assert single["experiment_type"] == "SINGLE_VARIABLE_EXPERIMENT"
    multi = _build([_variable("grid.step_size"), _variable("grid.levels", 5, 6)])
    assert multi["experiment_type"] == "MULTI_VARIABLE_EXPERIMENT"
    assert derive_experiment_type(multi["changed_variable"]) == "MULTI_VARIABLE_EXPERIMENT"

    mismatch = dict(single)
    mismatch["experiment_type"] = "MULTI_VARIABLE_EXPERIMENT"
    with pytest.raises(ValueError, match="does not match"):
        validate_experiment_manifest(mismatch)


def test_duplicate_and_noop_changed_variables_fail_closed() -> None:
    duplicate = [_variable("grid.step_size"), _variable("grid.step_size", 2, 3)]
    with pytest.raises(ValueError, match="duplicate"):
        canonical_changed_variables(duplicate)
    with pytest.raises(ValueError, match="no-op"):
        canonical_changed_variables([_variable("grid.step_size", 1, 1)])


def test_changed_variable_order_does_not_change_intent_identity() -> None:
    first = _build([_variable("grid.step_size"), _variable("grid.levels", 5, 6)])
    second = _build([_variable("grid.levels", 5, 6), _variable("grid.step_size")])
    assert first["changed_variable"] == second["changed_variable"]
    assert first["intent_identity"] == second["intent_identity"]


def test_multi_variable_attribution_must_be_joint_only() -> None:
    manifest = _build([_variable("grid.step_size"), _variable("grid.levels", 5, 6)])
    manifest["expected_effect"] = _effect("SINGLE_VARIABLE_EFFECT")
    with pytest.raises(ValueError, match="JOINT_EFFECT_ONLY"):
        validate_experiment_manifest(manifest)


def test_config_identity_is_deterministic_and_secret_free() -> None:
    raw = {
        "z": 3,
        "api_key": "SYNTHETIC_TEST_SECRET",
        "nested": {"password": "SYNTHETIC_TEST_PASSWORD", "value": 4},
        "a": 1,
    }
    sanitized = sanitize_config(raw)
    encoded = canonical_json_bytes(sanitized)
    identity_one = build_config_identity(raw)
    identity_two = build_config_identity({"a": 1, "nested": raw["nested"], "z": 3})
    assert identity_one == identity_two
    assert identity_one["sha256"] == hashlib.sha256(encoded).hexdigest()
    assert "SYNTHETIC_TEST_SECRET" not in encoded.decode("utf-8")
    assert "SYNTHETIC_TEST_PASSWORD" not in encoded.decode("utf-8")
    with pytest.raises(ValueError, match="relative path"):
        build_config_identity(raw, logical_path="C:/machine-specific/config.json")


@pytest.mark.parametrize(
    ("policy", "seed", "error"),
    [
        ({"mode": "DETERMINISTIC_NO_RNG", "ordering": "canonical"}, 0, "seed=null"),
        ({"mode": "SEEDED_DETERMINISTIC", "ordering": "canonical"}, None, "requires a seed"),
    ],
)
def test_determinism_policy_seed_mismatches_fail(
    policy: dict[str, str], seed: int | None, error: str
) -> None:
    with pytest.raises(ValueError, match=error):
        _build(policy=policy, seed=seed)


def test_valid_seeded_and_declared_nondeterministic_policies_pass() -> None:
    seeded = _build(
        policy={"mode": "SEEDED_DETERMINISTIC", "ordering": "canonical"},
        seed=42,
    )
    assert seeded["seed"] == 42
    declared = _build(
        policy={"mode": "NONDETERMINISTIC_DECLARED", "ordering": "canonical"},
        seed=None,
    )
    assert declared["status"] == "PLANNED"


@pytest.mark.parametrize("seed", [0, MAX_SEED])
def test_seed_bounds_accept_zero_and_maximum(seed: int) -> None:
    manifest = _build(
        policy={"mode": "SEEDED_DETERMINISTIC", "ordering": "canonical"},
        seed=seed,
    )
    assert manifest["seed"] == seed


@pytest.mark.parametrize("seed", [MAX_SEED + 1, -1, True])
def test_seed_bounds_reject_out_of_range_and_bool(seed: object) -> None:
    with pytest.raises(ValueError, match="seed"):
        _build(
            policy={"mode": "SEEDED_DETERMINISTIC", "ordering": "canonical"},
            seed=seed,  # type: ignore[arg-type]
        )


def test_schema_contract_matches_python_constants() -> None:
    schema_path = (
        Path(__file__).resolve().parents[2]
        / "artifacts"
        / "experiments"
        / "manifest.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(REQUIRED_FIELDS)
    assert schema["properties"]["schema_version"]["const"] == SCHEMA_VERSION
    assert set(schema["properties"]["experiment_type"]["enum"]) == EXPERIMENT_TYPES
    assert set(schema["properties"]["status"]["enum"]) == STATUSES
    assert (
        set(schema["properties"]["determinism_policy"]["properties"]["mode"]["enum"])
        == DETERMINISM_MODES
    )
    assert (
        set(schema["properties"]["expected_effect"]["properties"]["attribution"]["enum"])
        == ATTRIBUTIONS
    )
    assert (
        set(schema["properties"]["expected_effect"]["properties"]["direction"]["enum"])
        == EXPECTED_EFFECT_DIRECTIONS
    )
    assert schema["properties"]["seed"]["maximum"] == MAX_SEED


def test_explicit_timestamp_is_deterministic_and_utc_only() -> None:
    assert _build() == _build()
    with pytest.raises(ValueError, match="UTC RFC3339"):
        _build(timestamp="2026-08-29T12:34:56")
    with pytest.raises(ValueError, match="UTC RFC3339"):
        _build(timestamp="2026-08-29T12:34:56+00:00")
    with pytest.raises(ValueError, match="valid timestamp"):
        _build(timestamp="2026-02-30T12:34:56Z")


def test_completed_manifest_without_artifact_root_rejects_hand_constructed_bypass() -> None:
    planned = _build()
    validate_experiment_manifest(planned)
    fake_completed = dict(planned)
    fake_completed["status"] = "COMPLETED"
    fake_completed["generation_timestamp"] = "2026-08-29T12:34:57Z"
    fake_completed["output_artifact_identity"] = {
        "artifacts": [
            {
                "path": "nonexistent-result.json",
                "sha256": "d" * 64,
                "size_bytes": 123,
                "role": "primary",
            }
        ]
    }
    fake_completed["manifest_identity"] = compute_manifest_identity(fake_completed)
    with pytest.raises(ValueError, match="requires artifact_root"):
        validate_experiment_manifest(fake_completed)


def test_planned_and_completed_output_contract(tmp_path: Path) -> None:
    planned = _build()
    validate_experiment_manifest(planned)
    assert planned["output_artifact_identity"] is None
    invalid_planned = dict(planned)
    invalid_planned["output_artifact_identity"] = {"artifacts": []}
    with pytest.raises(ValueError, match="PLANNED"):
        validate_experiment_manifest(invalid_planned)

    with pytest.raises(TypeError):
        complete_experiment_manifest(planned, {"artifacts": []}, generation_timestamp=TIMESTAMP)

    output_path = tmp_path / "result.json"
    output_path.write_bytes(b"synthetic-result")
    output = collect_output_artifact_identity(
        tmp_path, ["result.json"], roles={"result.json": "primary"}
    )
    fake_hash = {"artifacts": [dict(output["artifacts"][0], sha256="d" * 64)]}
    with pytest.raises(ValueError, match="tamper detected"):
        complete_experiment_manifest(
            planned,
            fake_hash,
            generation_timestamp="2026-08-29T12:34:57Z",
            artifact_root=tmp_path,
        )
    wrong_size = {"artifacts": [dict(output["artifacts"][0], size_bytes=999)]}
    with pytest.raises(ValueError, match="tamper detected"):
        complete_experiment_manifest(
            planned,
            wrong_size,
            generation_timestamp="2026-08-29T12:34:57Z",
            artifact_root=tmp_path,
        )

    completed = complete_experiment_manifest(
        planned,
        output,
        generation_timestamp="2026-08-29T12:34:57Z",
        artifact_root=tmp_path,
    )
    assert completed["status"] == "COMPLETED"
    assert completed["output_artifact_identity"] == output
    assert completed["intent_identity"] == planned["intent_identity"]
    assert completed["generation_timestamp"] == "2026-08-29T12:34:57Z"
    assert completed["manifest_identity"] != planned["manifest_identity"]
    with pytest.raises(ValueError, match="requires artifact_root"):
        validate_experiment_manifest(completed)

    with pytest.raises(ValueError, match="earlier"):
        complete_experiment_manifest(
            planned,
            output,
            generation_timestamp="2026-08-29T12:34:55Z",
            artifact_root=tmp_path,
        )


def test_output_artifacts_are_sorted_and_tampering_is_detected(tmp_path: Path) -> None:
    (tmp_path / "b.json").write_bytes(b"b")
    (tmp_path / "a.json").write_bytes(b"a")
    output = collect_output_artifact_identity(tmp_path, ["b.json", "a.json"])
    assert [item["path"] for item in output["artifacts"]] == ["a.json", "b.json"]
    completed = complete_experiment_manifest(
        _build(),
        output,
        generation_timestamp="2026-08-29T12:34:57Z",
        artifact_root=tmp_path,
    )
    (tmp_path / "a.json").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="tamper detected"):
        validate_experiment_manifest(completed, artifact_root=tmp_path)


def test_intent_and_manifest_identity_projections_avoid_self_reference() -> None:
    manifest = _build()
    assert manifest["intent_identity"] == compute_intent_identity(manifest)
    assert manifest["manifest_identity"] == compute_manifest_identity(manifest)

    tampered = dict(manifest)
    tampered["hypothesis"] = "changed after pre-run"
    with pytest.raises(ValueError, match="identity verification failed"):
        validate_experiment_manifest(tampered)


def test_unknown_or_missing_fields_fail_closed() -> None:
    manifest = _build()
    unknown = dict(manifest)
    unknown["unexpected"] = True
    with pytest.raises(ValueError, match="unknown fields"):
        validate_experiment_manifest(unknown)
    missing = dict(manifest)
    del missing["experiment_id"]
    with pytest.raises(ValueError, match="missing fields"):
        validate_experiment_manifest(missing)
