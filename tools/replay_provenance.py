"""Deterministic provenance helpers for replay artifacts.

These helpers collect evidence that is explicitly supplied by a caller.  They
never infer a historical input from the current workspace.
"""

from __future__ import annotations

import hashlib
import json
import pickle
import platform
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Any, Iterable


REPLAY_DB_TABLES: tuple[tuple[str, str], ...] = (
    ("candles", "ts_utc"),
    ("binance_futures_klines", "open_time"),
    ("funding", "funding_time"),
    ("dvol", "ts_utc"),
)

_SECRET_KEY_NAMES = {
    "api_key",
    "apikey",
    "api_secret",
    "apisecret",
    "private_key",
    "privatekey",
    "secret",
    "password",
    "token",
    "credential",
    "webhook",
    "signature",
}


def sha256_file(path: str | Path) -> str:
    """Return a lower-case SHA-256 digest without loading the whole file."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize JSON with stable ordering and UTF-8 bytes."""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def write_canonical_json(path: str | Path, value: Any) -> None:
    """Write deterministic JSON bytes without an implicit newline."""

    Path(path).write_bytes(canonical_json_bytes(value))


def _is_secret_key(key: str) -> bool:
    normalized = key.casefold().replace("-", "_")
    if normalized in _SECRET_KEY_NAMES:
        return True
    if any(marker in normalized for marker in ("api_key", "api_secret", "private_key", "webhook", "credential")):
        return True
    return normalized.endswith(("_token", "_password", "_signature", "_secret"))


def sanitize_config(value: Any) -> Any:
    """Remove credentials/secrets recursively while retaining replay settings."""

    if isinstance(value, dict):
        return {
            str(key): sanitize_config(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
            if not _is_secret_key(str(key))
        }
    if isinstance(value, list):
        return [sanitize_config(item) for item in value]
    return value


def export_sanitized_config(input_path: str | Path, output_path: str | Path) -> str:
    """Export a stable sanitized config and return its SHA-256.

    The raw input is read only.  Both paths are explicit so a current local
    config cannot silently become historical provenance.
    """

    raw = json.loads(Path(input_path).read_text(encoding="utf-8"))
    write_canonical_json(output_path, sanitize_config(raw))
    return sha256_file(output_path)


def _git(repo_root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def collect_git_metadata(repo_root: str | Path) -> dict[str, Any]:
    """Collect commit/tree/ref and dirty evidence without changing the repo."""

    root = Path(repo_root)
    status = _git(root, "status", "--porcelain")
    return {
        "git_commit_sha": _git(root, "rev-parse", "HEAD"),
        "git_tree_sha": _git(root, "rev-parse", "HEAD^{tree}"),
        "branch_or_ref": _git(root, "symbolic-ref", "--short", "-q", "HEAD")
        or _git(root, "rev-parse", "--short", "HEAD"),
        "dirty": None if status is None else bool(status),
    }


def collect_runtime_metadata(dependency_lock_file: str | Path | None = None) -> dict[str, Any]:
    """Return runtime evidence and an optional explicitly selected lock hash."""

    lock_path = Path(dependency_lock_file) if dependency_lock_file else None
    return {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "dependency_lock_file": str(lock_path) if lock_path else None,
        "dependency_lock_sha256": sha256_file(lock_path) if lock_path else None,
    }


def collect_sqlite_metadata(
    db_path: str | Path,
    tables: Iterable[tuple[str, str]] = REPLAY_DB_TABLES,
) -> dict[str, Any]:
    """Collect deterministic metadata for replay tables from a read-only DB."""

    path = Path(db_path)
    table_specs = tuple(sorted(tables))
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_file(),
        "sha256": sha256_file(path) if path.is_file() else None,
        "size_bytes": path.stat().st_size if path.is_file() else None,
        "tables": [],
    }
    if not path.is_file():
        result["status"] = "missing"
        result["tables"] = [
            {"name": name, "timestamp_column": column, "status": "missing"}
            for name, column in table_specs
        ]
        return result

    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        result["status"] = "unreadable"
        result["error"] = type(exc).__name__
        return result

    try:
        result["schema_version"] = int(conn.execute("PRAGMA user_version").fetchone()[0])
        rows: list[dict[str, Any]] = []
        for table, timestamp_column in table_specs:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if exists is None:
                rows.append(
                    {"name": table, "timestamp_column": timestamp_column, "status": "missing"}
                )
                continue
            columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]
            if timestamp_column not in columns:
                rows.append(
                    {
                        "name": table,
                        "timestamp_column": timestamp_column,
                        "status": "timestamp_column_missing",
                        "columns": sorted(columns),
                    }
                )
                continue
            count, minimum, maximum = conn.execute(
                f'SELECT COUNT(*), MIN("{timestamp_column}"), MAX("{timestamp_column}") FROM "{table}"'
            ).fetchone()
            rows.append(
                {
                    "name": table,
                    "timestamp_column": timestamp_column,
                    "status": "ok",
                    "columns": sorted(columns),
                    "row_count": int(count),
                    "min_timestamp": minimum,
                    "max_timestamp": maximum,
                }
            )
        result["status"] = "ok"
        result["tables"] = rows
        meta_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone() is not None
        result["source_metadata"] = {"meta_table_present": meta_exists}
        if meta_exists:
            meta_columns = [row[1] for row in conn.execute('PRAGMA table_info("meta")')]
            meta_count = conn.execute('SELECT COUNT(*) FROM "meta"').fetchone()[0]
            result["source_metadata"].update(
                {"meta_columns": sorted(meta_columns), "meta_row_count": int(meta_count)}
            )
    finally:
        conn.close()
    return result


def _model_metadata(path: Path, relative_path: str) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "path": relative_path,
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
    }
    try:
        with path.open("rb") as handle:
            artifact = pickle.load(handle)
    except Exception as exc:  # inventory remains useful for opaque artifacts
        metadata["metadata_status"] = "unrecoverable"
        metadata["metadata_error"] = type(exc).__name__
        return metadata

    metadata["metadata_status"] = "ok"
    if isinstance(artifact, dict):
        for key in (
            "as_of",
            "train_start",
            "train_end",
            "validation_start",
            "validation_end",
            "threshold",
            "validation_cum",
            "validation_metric",
            "label_horizon",
        ):
            if key in artifact and isinstance(artifact[key], (str, int, float, bool, type(None))):
                metadata[key] = artifact[key]
        if "features" in artifact and isinstance(artifact["features"], list):
            metadata["features"] = [str(item) for item in artifact["features"]]
    return metadata


def collect_model_inventory(
    model_dir: str | Path,
    pattern: str = "sol_model*.pkl",
) -> list[dict[str, Any]]:
    """Return a stable, path-sorted inventory of local model artifacts."""

    root = Path(model_dir)
    if not root.is_dir():
        return []
    paths = sorted((item for item in root.glob(pattern) if item.is_file()), key=lambda item: item.name)
    return [_model_metadata(path, path.relative_to(root).as_posix()) for path in paths]


def collect_file_inventory(
    repo_root: str | Path,
    paths: Iterable[str | Path],
    roles: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Hash explicitly selected source/artifact files in stable logical order."""

    root = Path(repo_root).resolve()
    records: list[dict[str, Any]] = []
    for raw_path in paths:
        path = Path(raw_path)
        absolute = path if path.is_absolute() else root / path
        absolute = absolute.resolve()
        if not absolute.is_file():
            raise FileNotFoundError(absolute)
        logical = absolute.relative_to(root).as_posix()
        record = {
            "path": logical,
            "sha256": sha256_file(absolute),
            "size_bytes": absolute.stat().st_size,
        }
        if roles and logical in roles:
            record["role"] = roles[logical]
        records.append(record)
    return sorted(records, key=lambda item: item["path"])


DATASET_CACHE_FLAG = "--dataset-cache-dir"


def dataset_cache_from_argv(argv: Any) -> str | None:
    """The dataset-cache directory the recorded command was given, if any.

    Read from the manifest's own `argv`, so it cannot disagree with what the run
    was told to use. This matters more than it looks. The frozen canonical
    manifest names `--dataset-cache-dir <shared-dataset-cache>` in its argv --
    the path was even redacted to a placeholder -- while declaring
    `data_provenance_status: "known"`, `unknown_inputs: []` and
    `reproducibility_classification: "A_CANONICAL"`. The contradiction sat inside
    the artifact and nothing read it, so the run was treated as fully provenanced
    until the cache was gone and the numbers could not be reproduced.
    """

    if not isinstance(argv, list):
        return None
    for index, item in enumerate(argv):
        if not isinstance(item, str):
            continue
        if item == DATASET_CACHE_FLAG and index + 1 < len(argv):
            following = argv[index + 1]
            if isinstance(following, str) and following:
                return following
            return None
        if item.startswith(DATASET_CACHE_FLAG + "="):
            return item.split("=", 1)[1] or None
    return None


def collect_dataset_inputs(
    repo_root: str | Path,
    dataset_cache_dir: str | Path,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Bind every file in a dataset cache, or say why it cannot be bound.

    Returns ``(records, unknown_inputs)``. This is the input class that killed the
    canonical baseline: the strategy reads a cached feature dataset
    (`live_trading/signals.py` falls back to `load_cached("ETHUSDT")` when the
    shipped semantic-history CSV has no `start` column), the run was handed a
    cache directory, and no manifest field bound its contents. An enumerated
    input can be re-checked later; an implied one cannot, and nobody finds out
    until someone tries to re-run.

    A directory that is present binds whatever it currently holds -- including
    nothing. A directory that is *named but absent* cannot be bound at all, and
    is reported as an unknown input rather than silently omitted.
    """

    root = Path(repo_root).resolve()
    raw = Path(str(dataset_cache_dir))
    path = raw if raw.is_absolute() else root / raw
    if not path.is_dir():
        return [], [
            f"dataset_cache:{dataset_cache_dir} (named by argv but no longer "
            f"present, so its contents cannot be bound)"
        ]

    records: list[dict[str, Any]] = []
    for candidate in sorted(p for p in path.rglob("*") if p.is_file()):
        resolved = candidate.resolve()
        try:
            logical = resolved.relative_to(root).as_posix()
        except ValueError:
            # A cache outside the repository is still bindable by absolute path.
            logical = resolved.as_posix()
        records.append({
            "path": logical,
            "sha256": sha256_file(resolved),
            "size_bytes": resolved.stat().st_size,
        })
    return records, []


def data_provenance_status(
    db: dict[str, Any] | None,
    unknown_inputs: list[str],
) -> str:
    """``known`` only when every input class is actually bound.

    This used to be ``known`` whenever `market.db` looked fine, which is how a
    manifest came to claim complete data provenance while its own argv named a
    dataset cache whose contents were never recorded. The database being
    verifiable says nothing about the other inputs a replay reads.
    """

    if not db or db.get("status") != "ok":
        return "unknown"
    if unknown_inputs:
        return "partial"
    return "known"


def _with_dataset_evidence(
    known_evidence: dict[str, Any] | None,
    dataset_dir: str | None,
    dataset_inputs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Record the bound dataset inputs without discarding existing evidence."""

    evidence = dict(known_evidence or {})
    if dataset_dir:
        evidence["dataset_cache_dir"] = dataset_dir
        evidence["dataset_inputs"] = dataset_inputs
    return evidence


def _dataset_inputs_recorded(manifest: dict[str, Any]) -> bool:
    """Whether the manifest states what the dataset cache contained.

    Key presence, not truthiness: `build_manifest` records `dataset_inputs: []`
    for a cache that was present and empty, which is a complete answer and must
    not be mistaken for an omission. The check is therefore "did the record
    answer the question", not "is the answer non-empty".
    """

    evidence = manifest.get("known_evidence")
    return isinstance(evidence, dict) and "dataset_inputs" in evidence


class LevelAEligibilityError(ValueError):
    """Raised when an evidence manifest cannot be certified as Level A."""
    def __init__(self, missing: list[str]):
        self.missing = tuple(missing)
        super().__init__("Level A certification blocked: " + ", ".join(missing))


def _known(value: Any) -> bool:
    return value not in (None, "", "unknown")


def _known_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def assess_reproducibility(manifest: dict[str, Any]) -> dict[str, Any]:
    """Purely assess whether all required Level A evidence gates are present."""

    missing: list[str] = []

    for field in ("git_commit_sha", "git_tree_sha", "generation_code_sha", "generation_tree_sha"):
        if not _known(manifest.get(field)):
            missing.append(field)
    if manifest.get("dirty") is not False:
        missing.append("dirty_worktree")
    if manifest.get("generation_dirty_state") is not False:
        missing.append("generation_dirty_state")
    if not _known_sha(manifest.get("strategy_spec_sha256")):
        missing.append("strategy_spec_sha256")
    if not _known_sha(manifest.get("report_sha256")):
        missing.append("report_sha256")
    if not isinstance(manifest.get("report_size_bytes"), int) or manifest["report_size_bytes"] < 0:
        missing.append("report_size_bytes")

    for field in ("mode", "replay_start", "replay_end", "timezone"):
        if not _known(manifest.get(field)):
            missing.append(field)
    for field in ("argv", "replay_command"):
        value = manifest.get(field)
        if not isinstance(value, list) or not value or not all(isinstance(item, str) for item in value):
            missing.append(field)
    for field in ("execution_implementation", "deterministic_id_policy"):
        if not _known(manifest.get(field)):
            missing.append(field)

    for field in ("python_version", "platform", "dependency_lock_file"):
        if not _known(manifest.get(field)):
            missing.append(field)
    if not _known_sha(manifest.get("dependency_lock_hash")):
        missing.append("dependency_lock_hash")

    if manifest.get("config_provenance_status") != "known":
        missing.append("config_provenance")
    if not _known(manifest.get("sanitized_config_path")):
        missing.append("sanitized_config_path")
    if not _known_sha(manifest.get("config_sha256")):
        missing.append("config_sha256")

    if manifest.get("data_provenance_status") != "known":
        missing.append("data_provenance")
    # A dataset cache named by the run's own command has to be bound, or the
    # record has to admit it is not. Leaving it out is how the canonical baseline
    # came to look fully provenanced while one of its inputs was unrecorded.
    unknown_inputs = manifest.get("unknown_inputs")
    if isinstance(unknown_inputs, list) and unknown_inputs:
        missing.append("unknown_inputs")
    unbound_cache = dataset_cache_from_argv(manifest.get("argv"))
    if unbound_cache and not _dataset_inputs_recorded(manifest):
        missing.append("dataset_inputs")
    if not _known_sha(manifest.get("market_db_sha256")):
        missing.append("market_db_sha256")
    if not isinstance(manifest.get("market_db_size_bytes"), int) or manifest["market_db_size_bytes"] < 0:
        missing.append("market_db_size_bytes")
    db_metadata = manifest.get("market_db_metadata")
    if not isinstance(db_metadata, dict) or db_metadata.get("status") != "ok":
        missing.append("market_db_metadata")
    tables = manifest.get("market_db_tables")
    table_map = {row.get("name"): row for row in tables} if isinstance(tables, list) else {}
    for table, _column in REPLAY_DB_TABLES:
        if table_map.get(table, {}).get("status") != "ok":
            missing.append(f"market_db_table:{table}")
    if not manifest.get("market_data_sources"):
        missing.append("market_data_sources")

    if manifest.get("model_provenance_status") != "known":
        missing.append("model_provenance")
    if manifest.get("model_artifacts_complete") is not True:
        missing.append("model_artifacts_complete")
    model_usage = manifest.get("model_usage")
    models = manifest.get("model_artifacts")
    if model_usage == "artifacts":
        if not isinstance(models, list) or not models:
            missing.append("model_artifacts")
        else:
            for index, item in enumerate(models):
                if (
                    not isinstance(item, dict)
                    or not _known(item.get("path"))
                    or not _known_sha(item.get("sha256"))
                    or not isinstance(item.get("size_bytes"), int)
                ):
                    missing.append(f"model_artifact:{index}")
    elif model_usage == "none" and models == []:
        pass
    else:
        missing.append("model_usage")

    if manifest.get("feature_provenance_status") != "known":
        missing.append("feature_provenance")
    if manifest.get("feature_artifacts_complete") is not True:
        missing.append("feature_artifacts_complete")
    features = manifest.get("feature_artifacts")
    if not isinstance(features, list) or not features:
        missing.append("feature_artifacts")
    else:
        for index, item in enumerate(features):
            if not isinstance(item, dict) or not _known(item.get("path")) or not _known_sha(item.get("sha256")):
                missing.append(f"feature_artifact:{index}")

    return {
        "level_a_eligible": not missing,
        "classification": "A_CANONICAL" if not missing else "UNCLASSIFIED",
        "missing": missing,
    }


def _resolve_evidence_path(repo_root: Path, raw: Any) -> Path:
    path = Path(str(raw))
    return path if path.is_absolute() else repo_root / path


def _verify_file_evidence(
    issues: list[str],
    *,
    label: str,
    path: Path,
    expected_sha: Any,
    expected_size: Any = None,
) -> None:
    if not path.is_file():
        issues.append(f"evidence_missing:{label}")
        return
    if sha256_file(path) != expected_sha:
        issues.append(f"evidence_hash_mismatch:{label}")
    if isinstance(expected_size, int) and path.stat().st_size != expected_size:
        issues.append(f"evidence_size_mismatch:{label}")


def verify_level_a_evidence(
    manifest: dict[str, Any],
    *,
    repo_root: str | Path,
    strategy_spec_path: str | Path | None,
    model_dir: str | Path | None = None,
) -> list[str]:
    """Re-hash concrete Level-A evidence instead of trusting manifest strings."""
    root = Path(repo_root).resolve()
    issues: list[str] = []

    _verify_file_evidence(
        issues,
        label="report",
        path=_resolve_evidence_path(root, manifest.get("report_path")),
        expected_sha=manifest.get("report_sha256"),
        expected_size=manifest.get("report_size_bytes"),
    )
    _verify_file_evidence(
        issues,
        label="sanitized_config",
        path=_resolve_evidence_path(root, manifest.get("sanitized_config_path")),
        expected_sha=manifest.get("config_sha256"),
    )
    _verify_file_evidence(
        issues,
        label="dependency_lock",
        path=_resolve_evidence_path(root, manifest.get("dependency_lock_file")),
        expected_sha=manifest.get("dependency_lock_hash"),
    )

    db_meta = manifest.get("market_db_metadata")
    db_path = db_meta.get("path") if isinstance(db_meta, dict) else None
    if not db_path:
        issues.append("evidence_missing:market_db_path")
    else:
        _verify_file_evidence(
            issues,
            label="market_db",
            path=_resolve_evidence_path(root, db_path),
            expected_sha=manifest.get("market_db_sha256"),
            expected_size=manifest.get("market_db_size_bytes"),
        )

    if strategy_spec_path is None:
        issues.append("evidence_missing:strategy_spec_path")
    else:
        _verify_file_evidence(
            issues,
            label="strategy_spec",
            path=_resolve_evidence_path(root, strategy_spec_path),
            expected_sha=manifest.get("strategy_spec_sha256"),
        )

    features = manifest.get("feature_artifacts")
    if isinstance(features, list):
        for index, item in enumerate(features):
            if not isinstance(item, dict) or not item.get("path"):
                issues.append(f"evidence_missing:feature_artifact:{index}")
                continue
            _verify_file_evidence(
                issues,
                label=f"feature_artifact:{index}",
                path=_resolve_evidence_path(root, item["path"]),
                expected_sha=item.get("sha256"),
                expected_size=item.get("size_bytes"),
            )

    if manifest.get("model_usage") == "artifacts":
        if model_dir is None:
            issues.append("evidence_missing:model_dir")
        else:
            model_root = _resolve_evidence_path(root, model_dir)
            for index, item in enumerate(manifest.get("model_artifacts") or []):
                if not isinstance(item, dict) or not item.get("path"):
                    issues.append(f"evidence_missing:model_artifact:{index}")
                    continue
                _verify_file_evidence(
                    issues,
                    label=f"model_artifact:{index}",
                    path=_resolve_evidence_path(model_root, item["path"]),
                    expected_sha=item.get("sha256"),
                    expected_size=item.get("size_bytes"),
                )

    return issues


def certify_level_a(
    manifest: dict[str, Any],
    *,
    repo_root: str | Path | None = None,
    strategy_spec_path: str | Path | None = None,
    model_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Return a certified copy only after shape checks and concrete re-hashing."""
    assessment = assess_reproducibility(manifest)
    if not assessment["level_a_eligible"]:
        raise LevelAEligibilityError(assessment["missing"])
    if repo_root is None:
        raise LevelAEligibilityError(["verification_context:repo_root"])
    verification_issues = verify_level_a_evidence(
        manifest,
        repo_root=repo_root,
        strategy_spec_path=strategy_spec_path,
        model_dir=model_dir,
    )
    if verification_issues:
        raise LevelAEligibilityError(verification_issues)
    certified = dict(manifest)
    certified["reproducibility_classification"] = "A_CANONICAL"
    certified["artifact_status"] = "canonical"
    return certified


def build_manifest(
    *,
    repo_root: str | Path,
    report_path: str | Path,
    mode: str | None = None,
    replay_start: str | None = None,
    replay_end: str | None = None,
    timezone: str | None = None,
    execution_implementation: str | None = None,
    execution_profile: str | None = None,
    execution_semantics_version: str | None = None,
    scenario: Any = None,
    deterministic_id_policy: str | None = None,
    sanitized_config_path: str | Path | None = None,
    market_db_path: str | Path | None = None,
    dataset_cache_dir: str | Path | None = None,
    model_dir: str | Path | None = None,
    model_artifacts: list[dict[str, Any]] | None = None,
    model_artifacts_complete: bool | None = None,
    model_usage: str | None = None,
    feature_artifacts: list[dict[str, Any]] | None = None,
    feature_artifacts_complete: bool | None = None,
    known_evidence: dict[str, Any] | None = None,
    dependency_lock_file: str | Path | None = None,
    command: list[str] | None = None,
    artifact_role: str = "canonical_replay_output",
    artifact_status: str = "observed",
    accepted_by_spec: bool = False,
    accepted_spec_commit: str | None = None,
    strategy_spec_path: str | Path | None = None,
    strategy_spec_sha256: str | None = None,
    generation_metadata: dict[str, Any] | None = None,
    performance_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a manifest from explicit evidence and optional inventories."""

    root = Path(repo_root)
    report = Path(report_path)
    git = collect_git_metadata(root)
    runtime = collect_runtime_metadata(dependency_lock_file)
    config_hash = sha256_file(sanitized_config_path) if sanitized_config_path else None
    strategy_hash = strategy_spec_sha256 or (
        sha256_file(strategy_spec_path) if strategy_spec_path else None
    )
    db = collect_sqlite_metadata(market_db_path) if market_db_path else None
    # The dataset cache is derived from the recorded command unless the caller
    # states it explicitly, so a manifest cannot omit an input the run was given.
    dataset_dir = (
        str(dataset_cache_dir)
        if dataset_cache_dir is not None
        else dataset_cache_from_argv(command)
    )
    dataset_inputs: list[dict[str, Any]] = []
    unknown_inputs: list[str] = []
    if dataset_dir:
        dataset_inputs, unknown_inputs = collect_dataset_inputs(root, dataset_dir)
    generation = generation_metadata or git
    git_evidence = generation_metadata or git
    if model_artifacts is not None:
        models = model_artifacts
    elif model_usage == "none" and model_artifacts_complete is True:
        models = []
    else:
        models = collect_model_inventory(model_dir) if model_dir else None
    model_status = (
        "known"
        if model_artifacts_complete is True
        else "inventory_only"
        if models is not None
        else "unknown"
    )
    feature_status = (
        "known"
        if feature_artifacts_complete is True
        else "inventory_only"
        if feature_artifacts is not None
        else "unknown"
    )
    return {
        "schema_version": "1.0",
        "artifact_role": artifact_role,
        "artifact_status": artifact_status,
        "report_path": str(report),
        "report_sha256": sha256_file(report),
        "report_size_bytes": report.stat().st_size,
        "report_schema_version": None,
        "mode": mode,
        "replay_start": replay_start,
        "replay_end": replay_end,
        "timezone": timezone,
        "accepted_by_spec": accepted_by_spec,
        "accepted_spec_commit": accepted_spec_commit,
        "generation_code_sha": generation.get("git_commit_sha"),
        "generation_tree_sha": generation.get("git_tree_sha"),
        "generation_dirty_state": generation.get("dirty"),
        "git_commit_sha": git_evidence.get("git_commit_sha"),
        "git_tree_sha": git_evidence.get("git_tree_sha"),
        "branch_or_ref": git_evidence.get("branch_or_ref"),
        "dirty": git_evidence.get("dirty"),
        "strategy_spec_sha256": strategy_hash,
        "execution_engine": execution_implementation,
        "execution_implementation": execution_implementation,
        "execution_profile": execution_profile,
        "execution_semantics_version": execution_semantics_version,
        "scenario": scenario,
        "deterministic_id_policy": deterministic_id_policy,
        "config_provenance_status": "known" if config_hash else "unknown",
        "config_sha256": config_hash,
        "sanitized_config_path": str(sanitized_config_path) if sanitized_config_path else None,
        "data_provenance_status": data_provenance_status(db, unknown_inputs),
        "market_db_sha256": db.get("sha256") if db else None,
        "market_db_size_bytes": db.get("size_bytes") if db else None,
        "market_db_schema_version": db.get("schema_version") if db else None,
        "market_db_tables": db.get("tables") if db else None,
        "market_data_sources": db.get("source_metadata") if db else None,
        "market_db_metadata": db,
        "model_provenance_status": model_status,
        "model_artifacts": models,
        "model_artifacts_complete": model_artifacts_complete,
        "model_usage": model_usage,
        "feature_provenance_status": feature_status,
        "feature_artifacts": feature_artifacts,
        "feature_artifacts_complete": feature_artifacts_complete,
        "replay_command": command,
        "argv": command,
        "python_version": runtime["python_version"],
        "platform": runtime["platform"],
        "dependency_lock_file": runtime["dependency_lock_file"],
        "dependency_lock_hash": runtime["dependency_lock_sha256"],
        "reproducibility_classification": "UNCLASSIFIED",
        "known_evidence": _with_dataset_evidence(
            known_evidence, dataset_dir, dataset_inputs),
        "unknown_inputs": unknown_inputs,
        "notes": [],
        "performance_summary": performance_summary,
    }


def validate_manifest_document(
    document: dict[str, Any],
    schema_path: str | Path,
) -> None:
    """Validate the manifest contract without requiring a third-party package."""

    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    required = set(schema.get("required", []))
    missing = sorted(required.difference(document))
    if missing:
        raise ValueError(f"manifest missing required fields: {', '.join(missing)}")
    if schema.get("additionalProperties") is False:
        unknown = sorted(set(document).difference(schema.get("properties", {})))
        if unknown:
            raise ValueError(f"manifest has unknown fields: {', '.join(unknown)}")
    for field, definition in schema.get("properties", {}).items():
        choices = definition.get("enum")
        if choices is not None and field in document and document[field] not in choices:
            raise ValueError(f"{field} has unsupported value: {document[field]!r}")
    for field in (
        "report_sha256",
        "config_sha256",
        "market_db_sha256",
        "dependency_lock_hash",
        "strategy_spec_sha256",
    ):
        value = document.get(field)
        if value is not None and not re.fullmatch(r"[0-9a-f]{64}", str(value)):
            raise ValueError(f"{field} must be a lower-case SHA-256 or null")

    # Completeness has to be self-consistent, because nothing else can tell
    # whether a manifest was honest. Both of these were violated by the frozen
    # canonical manifest: it declared `data_provenance_status: "known"` with
    # `unknown_inputs: []` while its own argv named a dataset cache it never
    # bound. It read as the best-provenanced artifact in the repository and was
    # in fact the one whose numbers could not be reproduced.
    stated_unknown = document.get("unknown_inputs")
    if document.get("data_provenance_status") == "known":
        if isinstance(stated_unknown, list) and stated_unknown:
            raise ValueError(
                "data_provenance_status is 'known' but unknown_inputs is not "
                f"empty: {stated_unknown}")
        unbound = dataset_cache_from_argv(document.get("argv"))
        if unbound and not _dataset_inputs_recorded(document):
            raise ValueError(
                f"argv names a dataset cache ({unbound}) but no dataset inputs "
                f"are recorded, while data_provenance_status claims 'known'; "
                f"bind the cache contents or list it in unknown_inputs")
