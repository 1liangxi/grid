"""Pure provenance and identity helpers for canonical experiments.

The module deliberately keeps experiment provenance separate from replay
provenance.  It binds intent before an output exists and makes all derived
identities from explicit, canonical JSON projections.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from tools.replay_provenance import canonical_json_bytes, sanitize_config, sha256_file


SCHEMA_VERSION = "1.0"
EXPERIMENT_TYPES = {
    "SINGLE_VARIABLE_EXPERIMENT",
    "MULTI_VARIABLE_EXPERIMENT",
}
STATUSES = {"PLANNED", "COMPLETED"}
DETERMINISM_MODES = {
    "DETERMINISTIC_NO_RNG",
    "SEEDED_DETERMINISTIC",
    "NONDETERMINISTIC_DECLARED",
}
MAX_SEED = 18446744073709551615
EXPECTED_EFFECT_DIRECTIONS = {"increase", "decrease", "no_change", "change"}
ATTRIBUTIONS = {"SINGLE_VARIABLE_EFFECT", "JOINT_EFFECT_ONLY"}

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_EXPERIMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$"
)

REQUIRED_FIELDS = (
    "schema_version",
    "experiment_id",
    "base_repo_sha",
    "base_tree_identity",
    "data_sha256",
    "config_identity",
    "hypothesis",
    "changed_variable",
    "expected_effect",
    "execution_semantics_or_adapter_identity",
    "determinism_policy",
    "seed",
    "output_artifact_identity",
    "generation_timestamp",
    "environment_identity",
    "experiment_type",
    "status",
    "intent_identity",
    "manifest_identity",
)

INTENT_FIELDS = (
    "schema_version",
    "experiment_id",
    "base_repo_sha",
    "base_tree_identity",
    "data_sha256",
    "config_identity",
    "hypothesis",
    "changed_variable",
    "expected_effect",
    "execution_semantics_or_adapter_identity",
    "determinism_policy",
    "seed",
    "environment_identity",
)


class ExperimentValidationError(ValueError):
    """Raised when an experiment manifest violates its semantic contract."""


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _non_empty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ExperimentValidationError(f"{field} must be a non-empty trimmed string")
    return value


def _sha256(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ExperimentValidationError(f"{field} must be a lower-case SHA-256")
    return value


def _git_sha(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _GIT_SHA_RE.fullmatch(value):
        raise ExperimentValidationError(f"{field} must be a 40-character Git SHA")
    return value


def _logical_path(value: Any, field: str) -> str:
    path = _non_empty_string(value, field)
    if (
        path.startswith("/")
        or re.match(r"^[A-Za-z]:", path)
        or "\\" in path
        or any(part in {"", ".", ".."} for part in path.split("/"))
    ):
        raise ExperimentValidationError(f"{field} must be a repository/logical relative path")
    return path


def _exact_keys(value: Mapping[str, Any], required: set[str], optional: set[str], field: str) -> None:
    keys = set(value)
    missing = sorted(required - keys)
    unknown = sorted(keys - required - optional)
    if missing:
        raise ExperimentValidationError(f"{field} missing fields: {', '.join(missing)}")
    if unknown:
        raise ExperimentValidationError(f"{field} has unknown fields: {', '.join(unknown)}")


def _canonical_value(value: Any, field: str) -> bytes:
    try:
        return canonical_json_bytes(value)
    except (TypeError, ValueError) as exc:
        raise ExperimentValidationError(f"{field} must be canonical JSON") from exc


def canonical_changed_variables(changed_variable: Any) -> list[dict[str, Any]]:
    """Validate and return the changed-variable set in canonical order."""

    if not isinstance(changed_variable, list) or not changed_variable:
        raise ExperimentValidationError("changed_variable must be a non-empty array")

    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for index, raw_entry in enumerate(changed_variable):
        if not isinstance(raw_entry, Mapping):
            raise ExperimentValidationError(f"changed_variable[{index}] must be an object")
        entry = dict(raw_entry)
        _exact_keys(
            entry,
            {"scope", "locator", "baseline_value", "experiment_value"},
            set(),
            f"changed_variable[{index}]",
        )
        scope = _non_empty_string(entry["scope"], f"changed_variable[{index}].scope")
        locator = _non_empty_string(entry["locator"], f"changed_variable[{index}].locator")
        key = (scope, locator)
        if key in seen:
            raise ExperimentValidationError(
                f"duplicate changed variable locator: ({scope!r}, {locator!r})"
            )
        seen.add(key)

        baseline_bytes = _canonical_value(
            entry["baseline_value"], f"changed_variable[{index}].baseline_value"
        )
        experiment_bytes = _canonical_value(
            entry["experiment_value"], f"changed_variable[{index}].experiment_value"
        )
        if baseline_bytes == experiment_bytes:
            raise ExperimentValidationError(f"changed_variable[{index}] is a no-op")
        records.append(
            {
                "scope": scope,
                "locator": locator,
                "baseline_value": entry["baseline_value"],
                "experiment_value": entry["experiment_value"],
            }
        )
    return sorted(records, key=lambda item: (item["scope"], item["locator"]))


def derive_experiment_type(changed_variable: Any) -> str:
    """Derive experiment type from the validated changed-variable count."""

    count = len(canonical_changed_variables(changed_variable))
    return "SINGLE_VARIABLE_EXPERIMENT" if count == 1 else "MULTI_VARIABLE_EXPERIMENT"


def build_config_identity(config: Any, *, logical_path: str | None = None) -> dict[str, str]:
    """Return an identity for explicit sanitized experiment-relevant config."""

    sanitized = sanitize_config(config)
    identity = {
        "format": "canonical-sanitized-json-v1",
        "sha256": _sha256_bytes(_canonical_value(sanitized, "config")),
    }
    if logical_path is not None:
        identity["path"] = _logical_path(logical_path, "config_identity.path")
    return identity


def collect_output_artifact_identity(
    root: str | Path,
    paths: Iterable[str | Path],
    *,
    roles: Mapping[str, str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Hash explicitly selected output files using logical relative paths."""

    root_path = Path(root).resolve()
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_path in paths:
        path = Path(raw_path)
        if path.is_absolute():
            raise ExperimentValidationError("output artifact paths must be relative")
        logical = _logical_path(path.as_posix(), "output_artifact_identity.artifacts.path")
        if logical in seen:
            raise ExperimentValidationError(f"duplicate output artifact path: {logical}")
        seen.add(logical)
        absolute = (root_path / path).resolve()
        try:
            absolute.relative_to(root_path)
        except ValueError as exc:
            raise ExperimentValidationError(f"output artifact escapes root: {logical}") from exc
        if not absolute.is_file():
            raise FileNotFoundError(absolute)
        role = roles.get(logical, "output") if roles is not None else "output"
        records.append(
            {
                "path": logical,
                "sha256": sha256_file(absolute),
                "size_bytes": absolute.stat().st_size,
                "role": _non_empty_string(role, f"output artifact role for {logical}"),
            }
        )
    if not records:
        raise ExperimentValidationError("at least one output artifact is required")
    records.sort(key=lambda item: item["path"])
    return {"artifacts": records}


def _validate_config_identity(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise ExperimentValidationError("config_identity must be an object")
    identity = dict(value)
    _exact_keys(identity, {"format", "sha256"}, {"path"}, "config_identity")
    if identity["format"] != "canonical-sanitized-json-v1":
        raise ExperimentValidationError("config_identity.format is unsupported")
    _sha256(identity["sha256"], "config_identity.sha256")
    if "path" in identity:
        _logical_path(identity["path"], "config_identity.path")


def _validate_expected_effect(value: Any, experiment_type: str) -> None:
    if not isinstance(value, Mapping):
        raise ExperimentValidationError("expected_effect must be an object")
    effect = dict(value)
    _exact_keys(
        effect,
        {"metric", "direction", "description", "attribution"},
        set(),
        "expected_effect",
    )
    _non_empty_string(effect["metric"], "expected_effect.metric")
    if effect["direction"] not in EXPECTED_EFFECT_DIRECTIONS:
        raise ExperimentValidationError("expected_effect.direction is unsupported")
    _non_empty_string(effect["description"], "expected_effect.description")
    if effect["attribution"] not in ATTRIBUTIONS:
        raise ExperimentValidationError("expected_effect.attribution is unsupported")
    expected = (
        "SINGLE_VARIABLE_EFFECT"
        if experiment_type == "SINGLE_VARIABLE_EXPERIMENT"
        else "JOINT_EFFECT_ONLY"
    )
    if effect["attribution"] != expected:
        raise ExperimentValidationError(
            f"expected_effect.attribution must be {expected} for {experiment_type}"
        )


def _validate_execution_identity(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise ExperimentValidationError(
            "execution_semantics_or_adapter_identity must be an object"
        )
    identity = dict(value)
    _exact_keys(identity, {"name", "version", "identity"}, set(), "execution identity")
    _non_empty_string(identity["name"], "execution identity.name")
    _non_empty_string(identity["version"], "execution identity.version")
    _non_empty_string(identity["identity"], "execution identity.identity")


def _validate_determinism(value: Any, seed: Any) -> None:
    if not isinstance(value, Mapping):
        raise ExperimentValidationError("determinism_policy must be an object")
    policy = dict(value)
    _exact_keys(policy, {"mode", "ordering"}, set(), "determinism_policy")
    if policy["mode"] not in DETERMINISM_MODES:
        raise ExperimentValidationError("determinism_policy.mode is unsupported")
    _non_empty_string(policy["ordering"], "determinism_policy.ordering")

    valid_seed = seed is None or (
        isinstance(seed, int)
        and not isinstance(seed, bool)
        and 0 <= seed <= MAX_SEED
    )
    if not valid_seed:
        raise ExperimentValidationError("seed must be null or a non-negative integer")
    if policy["mode"] == "DETERMINISTIC_NO_RNG" and seed is not None:
        raise ExperimentValidationError("DETERMINISTIC_NO_RNG requires seed=null")
    if policy["mode"] == "SEEDED_DETERMINISTIC" and seed is None:
        raise ExperimentValidationError("SEEDED_DETERMINISTIC requires a seed")


def _validate_output_identity(value: Any, artifact_root: Path | None = None) -> None:
    if not isinstance(value, Mapping):
        raise ExperimentValidationError("output_artifact_identity must be an object")
    identity = dict(value)
    _exact_keys(identity, {"artifacts"}, set(), "output_artifact_identity")
    artifacts = identity["artifacts"]
    if not isinstance(artifacts, list) or not artifacts:
        raise ExperimentValidationError("completed experiments require output artifacts")
    paths: list[str] = []
    for index, raw_artifact in enumerate(artifacts):
        if not isinstance(raw_artifact, Mapping):
            raise ExperimentValidationError(f"output artifact {index} must be an object")
        artifact = dict(raw_artifact)
        _exact_keys(
            artifact,
            {"path", "sha256", "size_bytes", "role"},
            set(),
            f"output artifact {index}",
        )
        path = _logical_path(artifact["path"], f"output artifact {index}.path")
        _sha256(artifact["sha256"], f"output artifact {index}.sha256")
        if not isinstance(artifact["size_bytes"], int) or isinstance(artifact["size_bytes"], bool) or artifact["size_bytes"] < 0:
            raise ExperimentValidationError(f"output artifact {index}.size_bytes is invalid")
        _non_empty_string(artifact["role"], f"output artifact {index}.role")
        paths.append(path)
        if artifact_root is not None:
            absolute = (artifact_root / Path(path)).resolve()
            try:
                absolute.relative_to(artifact_root)
            except ValueError as exc:
                raise ExperimentValidationError(f"output artifact escapes root: {path}") from exc
            if not absolute.is_file():
                raise ExperimentValidationError(f"output artifact is missing: {path}")
            if absolute.stat().st_size != artifact["size_bytes"] or sha256_file(absolute) != artifact["sha256"]:
                raise ExperimentValidationError(f"output artifact tamper detected: {path}")
    if len(paths) != len(set(paths)):
        raise ExperimentValidationError("output artifact paths must be unique")
    if paths != sorted(paths):
        raise ExperimentValidationError("output artifacts must be sorted by path")


def _timestamp_datetime(value: Any) -> datetime:
    if not isinstance(value, str) or not _TIMESTAMP_RE.fullmatch(value):
        raise ExperimentValidationError("generation_timestamp must be canonical UTC RFC3339")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ExperimentValidationError("generation_timestamp is not a valid timestamp") from exc


def _validate_timestamp(value: Any) -> None:
    _timestamp_datetime(value)


def _validate_environment(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise ExperimentValidationError("environment_identity must be an object")
    environment = dict(value)
    _exact_keys(
        environment,
        {"python_version", "platform", "dependency_lock_sha256", "toolchain_identity"},
        set(),
        "environment_identity",
    )
    _non_empty_string(environment["python_version"], "environment_identity.python_version")
    _non_empty_string(environment["platform"], "environment_identity.platform")
    if environment["dependency_lock_sha256"] is not None:
        _sha256(environment["dependency_lock_sha256"], "environment_identity.dependency_lock_sha256")
    _non_empty_string(environment["toolchain_identity"], "environment_identity.toolchain_identity")


def _intent_projection(document: Mapping[str, Any]) -> dict[str, Any]:
    projection = {field: document[field] for field in INTENT_FIELDS}
    projection["changed_variable"] = canonical_changed_variables(projection["changed_variable"])
    return projection


def compute_intent_identity(document: Mapping[str, Any]) -> str:
    """Hash the pre-run intent projection, excluding output and self-identities."""

    return _sha256_bytes(_canonical_value(_intent_projection(document), "intent projection"))


def compute_manifest_identity(document: Mapping[str, Any]) -> str:
    """Hash the complete canonical manifest after removing its own identity."""

    projection = dict(document)
    projection.pop("manifest_identity", None)
    return _sha256_bytes(_canonical_value(projection, "manifest projection"))


def _validate_document(document: Mapping[str, Any], artifact_root: Path | None = None) -> None:
    keys = set(document)
    missing = sorted(set(REQUIRED_FIELDS) - keys)
    unknown = sorted(keys - set(REQUIRED_FIELDS))
    if missing:
        raise ExperimentValidationError(f"manifest missing fields: {', '.join(missing)}")
    if unknown:
        raise ExperimentValidationError(f"manifest has unknown fields: {', '.join(unknown)}")

    if document["schema_version"] != SCHEMA_VERSION:
        raise ExperimentValidationError("unsupported schema_version")
    experiment_id = _non_empty_string(document["experiment_id"], "experiment_id")
    if not _EXPERIMENT_ID_RE.fullmatch(experiment_id):
        raise ExperimentValidationError("experiment_id has unsupported format")
    _git_sha(document["base_repo_sha"], "base_repo_sha")
    _git_sha(document["base_tree_identity"], "base_tree_identity")
    _sha256(document["data_sha256"], "data_sha256")
    _validate_config_identity(document["config_identity"])
    _non_empty_string(document["hypothesis"], "hypothesis")

    canonical_changed = canonical_changed_variables(document["changed_variable"])
    if document["changed_variable"] != canonical_changed:
        raise ExperimentValidationError("changed_variable must be sorted canonically")
    derived_type = derive_experiment_type(canonical_changed)
    if document["experiment_type"] != derived_type:
        raise ExperimentValidationError("experiment_type does not match changed_variable count")
    if document["experiment_type"] not in EXPERIMENT_TYPES:
        raise ExperimentValidationError("unsupported experiment_type")

    _validate_expected_effect(document["expected_effect"], derived_type)
    _validate_execution_identity(document["execution_semantics_or_adapter_identity"])
    _validate_determinism(document["determinism_policy"], document["seed"])

    if document["status"] not in STATUSES:
        raise ExperimentValidationError("unsupported status")
    if document["status"] == "PLANNED":
        if document["output_artifact_identity"] is not None:
            raise ExperimentValidationError("PLANNED experiments require null output identity")
    else:
        if document["output_artifact_identity"] is None:
            raise ExperimentValidationError("COMPLETED experiments require output identity")
        _validate_output_identity(document["output_artifact_identity"], artifact_root)

    _validate_timestamp(document["generation_timestamp"])
    _validate_environment(document["environment_identity"])
    _sha256(document["intent_identity"], "intent_identity")
    _sha256(document["manifest_identity"], "manifest_identity")


def validate_experiment_manifest(
    document: Mapping[str, Any], *, artifact_root: str | Path | None = None
) -> None:
    """Fail closed on shape, cross-field semantics, identities, or tampering."""

    if not isinstance(document, Mapping):
        raise ExperimentValidationError("experiment manifest must be an object")
    if document.get("status") == "COMPLETED" and artifact_root is None:
        raise ExperimentValidationError(
            "COMPLETED manifest validation requires artifact_root"
        )
    root = Path(artifact_root).resolve() if artifact_root is not None else None
    _validate_document(document, root)
    expected_intent = compute_intent_identity(document)
    if document["intent_identity"] != expected_intent:
        raise ExperimentValidationError("intent_identity verification failed")
    expected_manifest = compute_manifest_identity(document)
    if document["manifest_identity"] != expected_manifest:
        raise ExperimentValidationError("manifest_identity verification failed")


def build_experiment_manifest(
    *,
    experiment_id: str,
    base_repo_sha: str,
    base_tree_identity: str,
    data_sha256: str,
    config_identity: Mapping[str, Any],
    hypothesis: str,
    changed_variable: list[Mapping[str, Any]],
    expected_effect: Mapping[str, Any],
    execution_semantics_or_adapter_identity: Mapping[str, Any],
    determinism_policy: Mapping[str, Any],
    seed: int | None,
    generation_timestamp: str,
    environment_identity: Mapping[str, Any],
    schema_version: str = SCHEMA_VERSION,
) -> dict[str, Any]:
    """Build and fully verify a PLANNED experiment manifest."""

    canonical_changed = canonical_changed_variables(changed_variable)
    document: dict[str, Any] = {
        "schema_version": schema_version,
        "experiment_id": experiment_id,
        "base_repo_sha": base_repo_sha,
        "base_tree_identity": base_tree_identity,
        "data_sha256": data_sha256,
        "config_identity": dict(config_identity),
        "hypothesis": hypothesis,
        "changed_variable": canonical_changed,
        "expected_effect": dict(expected_effect),
        "execution_semantics_or_adapter_identity": dict(
            execution_semantics_or_adapter_identity
        ),
        "determinism_policy": dict(determinism_policy),
        "seed": seed,
        "generation_timestamp": generation_timestamp,
        "environment_identity": dict(environment_identity),
        "experiment_type": derive_experiment_type(canonical_changed),
        "status": "PLANNED",
        "intent_identity": "0" * 64,
        "manifest_identity": "0" * 64,
        "output_artifact_identity": None,
    }
    _validate_document(document)
    document["intent_identity"] = compute_intent_identity(document)
    document["manifest_identity"] = compute_manifest_identity(document)
    validate_experiment_manifest(document)
    return document


def complete_experiment_manifest(
    planned_manifest: Mapping[str, Any],
    output_artifact_identity: Mapping[str, Any],
    *,
    generation_timestamp: str,
    artifact_root: str | Path,
) -> dict[str, Any]:
    """Transition a validated planned manifest to completed with verified bytes."""

    validate_experiment_manifest(planned_manifest)
    if planned_manifest["status"] != "PLANNED":
        raise ExperimentValidationError("only PLANNED manifests can be completed")
    if artifact_root is None:
        raise ExperimentValidationError("artifact_root is required for completion")
    if not isinstance(output_artifact_identity, Mapping):
        raise ExperimentValidationError("output_artifact_identity is required for completion")
    completion_time = _timestamp_datetime(generation_timestamp)
    planned_time = _timestamp_datetime(planned_manifest["generation_timestamp"])
    if completion_time < planned_time:
        raise ExperimentValidationError(
            "completion generation_timestamp cannot be earlier than planned timestamp"
        )
    completed = dict(planned_manifest)
    completed["status"] = "COMPLETED"
    completed["output_artifact_identity"] = dict(output_artifact_identity)
    completed["generation_timestamp"] = generation_timestamp
    completed["manifest_identity"] = compute_manifest_identity(completed)
    validate_experiment_manifest(completed, artifact_root=artifact_root)
    if completed["intent_identity"] != planned_manifest["intent_identity"]:
        raise ExperimentValidationError("completion changed intent_identity")
    return completed
