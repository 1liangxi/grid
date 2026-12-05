"""Machine-enforceable governance for candidate-family selection and promotion.

Canonical experiment manifests bind one experiment.  This module binds the
second-order decision made across a family of experiments so that a completed
experiment cannot silently become a promoted candidate after adaptive mining.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from tools.replay_provenance import canonical_json_bytes, write_canonical_json


SCHEMA_VERSION = "1.0"
CLAIM_SCOPES = {"EXPLORATORY", "PROMOTION"}
EVIDENCE_CLASSES = {
    "DEVELOPMENT_REUSE",
    "CROSS_WINDOW_ROBUSTNESS",
    "VERIFIED_HISTORICAL_OOS",
    "PROSPECTIVE_OOS",
}
VALIDATION_DESIGNS = {
    "IN_SAMPLE_DEVELOPMENT",
    "FROZEN_CROSS_WINDOW",
    "PREDECLARED_HOLDOUT",
    "WALK_FORWARD",
    "PROSPECTIVE",
}
SELECTION_DIRECTIONS = {"maximize", "minimize"}
SELECTION_BIAS_CONTROLS = {
    "NONE_EXPLORATORY",
    "HOLM",
    "FDR_BH",
    "WHITE_REALITY_CHECK",
    "SPA",
    "DEFLATED_SHARPE_RATIO",
    "PBO",
    "PREDECLARED_SINGLE_CANDIDATE",
}
DECISIONS = {"PROMOTE", "KEEP_RESEARCH", "REJECT"}

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$"
)


class ResearchSelectionError(ValueError):
    """Raised when candidate selection or promotion governance is invalid."""


def _hash(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def _non_empty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ResearchSelectionError(f"{field} must be a non-empty trimmed string")
    return value


def _sha256(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ResearchSelectionError(f"{field} must be a lower-case SHA-256")
    return value


def _timestamp(value: Any, field: str = "generation_timestamp") -> str:
    if not isinstance(value, str) or not _TIMESTAMP_RE.fullmatch(value):
        raise ResearchSelectionError(f"{field} must be canonical UTC RFC3339")
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ResearchSelectionError(f"{field} is not a valid timestamp") from exc
    return value


def _exact_keys(value: Mapping[str, Any], required: set[str], field: str) -> None:
    keys = set(value)
    missing = sorted(required - keys)
    unknown = sorted(keys - required)
    if missing:
        raise ResearchSelectionError(f"{field} missing fields: {', '.join(missing)}")
    if unknown:
        raise ResearchSelectionError(f"{field} has unknown fields: {', '.join(unknown)}")


def _canonical_candidates(values: Any) -> list[str]:
    if not isinstance(values, list) or not values:
        raise ResearchSelectionError("candidate_intent_identities must be a non-empty array")
    candidates = [_sha256(value, "candidate intent identity") for value in values]
    if len(candidates) != len(set(candidates)):
        raise ResearchSelectionError("candidate intent identities must be unique")
    if candidates != sorted(candidates):
        raise ResearchSelectionError("candidate intent identities must be sorted")
    return candidates


def family_identity_projection(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Return the immutable pre-result selection-plan projection."""
    return {
        key: plan[key]
        for key in (
            "schema_version",
            "document_type",
            "family_id",
            "claim_scope",
            "evidence_class",
            "validation_design",
            "candidate_intent_identities",
            "family_size",
            "selection_metric",
            "selection_direction",
            "selection_rule",
            "selection_bias_control",
        )
    }


def compute_family_identity(plan: Mapping[str, Any]) -> str:
    return _hash(family_identity_projection(plan))


def _validate_bias_control(value: Any, *, family_size: int, claim_scope: str) -> None:
    if not isinstance(value, Mapping):
        raise ResearchSelectionError("selection_bias_control must be an object")
    control = dict(value)
    _exact_keys(control, {"method", "description"}, "selection_bias_control")
    method = control["method"]
    if method not in SELECTION_BIAS_CONTROLS:
        raise ResearchSelectionError("selection_bias_control.method is unsupported")
    _non_empty(control["description"], "selection_bias_control.description")
    if claim_scope == "PROMOTION" and method == "NONE_EXPLORATORY":
        raise ResearchSelectionError(
            "PROMOTION requires an explicit non-exploratory selection-bias control"
        )
    if family_size > 1 and method == "PREDECLARED_SINGLE_CANDIDATE":
        raise ResearchSelectionError(
            "PREDECLARED_SINGLE_CANDIDATE is only valid for family_size=1"
        )


def validate_selection_plan(plan: Mapping[str, Any]) -> None:
    """Validate a pre-result candidate-family plan and its promotion boundary."""
    if not isinstance(plan, Mapping):
        raise ResearchSelectionError("selection plan must be an object")
    _exact_keys(
        plan,
        {
            "schema_version",
            "document_type",
            "family_id",
            "claim_scope",
            "evidence_class",
            "validation_design",
            "candidate_intent_identities",
            "family_size",
            "selection_metric",
            "selection_direction",
            "selection_rule",
            "selection_bias_control",
            "generation_timestamp",
            "family_identity",
        },
        "selection plan",
    )
    if plan["schema_version"] != SCHEMA_VERSION:
        raise ResearchSelectionError("unsupported schema_version")
    if plan["document_type"] != "SELECTION_PLAN":
        raise ResearchSelectionError("document_type must be SELECTION_PLAN")
    family_id = _non_empty(plan["family_id"], "family_id")
    if not _ID_RE.fullmatch(family_id):
        raise ResearchSelectionError("family_id has unsupported format")
    if plan["claim_scope"] not in CLAIM_SCOPES:
        raise ResearchSelectionError("claim_scope is unsupported")
    if plan["evidence_class"] not in EVIDENCE_CLASSES:
        raise ResearchSelectionError("evidence_class is unsupported")
    if plan["validation_design"] not in VALIDATION_DESIGNS:
        raise ResearchSelectionError("validation_design is unsupported")
    candidates = _canonical_candidates(plan["candidate_intent_identities"])
    if not isinstance(plan["family_size"], int) or isinstance(plan["family_size"], bool):
        raise ResearchSelectionError("family_size must be an integer")
    if plan["family_size"] != len(candidates):
        raise ResearchSelectionError("family_size must equal the frozen candidate set size")
    _non_empty(plan["selection_metric"], "selection_metric")
    if plan["selection_direction"] not in SELECTION_DIRECTIONS:
        raise ResearchSelectionError("selection_direction is unsupported")
    _non_empty(plan["selection_rule"], "selection_rule")
    _validate_bias_control(
        plan["selection_bias_control"],
        family_size=plan["family_size"],
        claim_scope=plan["claim_scope"],
    )
    _timestamp(plan["generation_timestamp"])
    _sha256(plan["family_identity"], "family_identity")

    if plan["claim_scope"] == "PROMOTION":
        if plan["evidence_class"] == "DEVELOPMENT_REUSE":
            raise ResearchSelectionError("PROMOTION cannot rely on DEVELOPMENT_REUSE")
        if plan["validation_design"] == "IN_SAMPLE_DEVELOPMENT":
            raise ResearchSelectionError("PROMOTION cannot use IN_SAMPLE_DEVELOPMENT")

    if plan["family_identity"] != compute_family_identity(plan):
        raise ResearchSelectionError("family_identity verification failed")


def build_selection_plan(
    *,
    family_id: str,
    claim_scope: str,
    evidence_class: str,
    validation_design: str,
    candidate_intent_identities: Sequence[str],
    selection_metric: str,
    selection_direction: str,
    selection_rule: str,
    selection_bias_control: Mapping[str, Any],
    generation_timestamp: str,
) -> dict[str, Any]:
    candidates = sorted(candidate_intent_identities)
    plan: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "document_type": "SELECTION_PLAN",
        "family_id": family_id,
        "claim_scope": claim_scope,
        "evidence_class": evidence_class,
        "validation_design": validation_design,
        "candidate_intent_identities": candidates,
        "family_size": len(candidates),
        "selection_metric": selection_metric,
        "selection_direction": selection_direction,
        "selection_rule": selection_rule,
        "selection_bias_control": dict(selection_bias_control),
        "generation_timestamp": generation_timestamp,
        "family_identity": "0" * 64,
    }
    plan["family_identity"] = compute_family_identity(plan)
    validate_selection_plan(plan)
    return plan


def _canonical_results(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ResearchSelectionError("candidate_results must be a non-empty array")
    results: list[dict[str, Any]] = []
    for index, raw in enumerate(value):
        if not isinstance(raw, Mapping):
            raise ResearchSelectionError(f"candidate_results[{index}] must be an object")
        item = dict(raw)
        _exact_keys(
            item,
            {"intent_identity", "manifest_identity", "metric_value"},
            f"candidate_results[{index}]",
        )
        intent = _sha256(item["intent_identity"], f"candidate_results[{index}].intent_identity")
        manifest = _sha256(item["manifest_identity"], f"candidate_results[{index}].manifest_identity")
        metric = item["metric_value"]
        if not isinstance(metric, (int, float)) or isinstance(metric, bool) or not math.isfinite(float(metric)):
            raise ResearchSelectionError(f"candidate_results[{index}].metric_value must be finite")
        results.append(
            {
                "intent_identity": intent,
                "manifest_identity": manifest,
                "metric_value": metric,
            }
        )
    intents = [item["intent_identity"] for item in results]
    if len(intents) != len(set(intents)):
        raise ResearchSelectionError("candidate result intent identities must be unique")
    if results != sorted(results, key=lambda item: item["intent_identity"]):
        raise ResearchSelectionError("candidate_results must be sorted by intent_identity")
    return results


def compute_decision_identity(decision: Mapping[str, Any]) -> str:
    projection = dict(decision)
    projection.pop("decision_identity", None)
    return _hash(projection)


def _best_intents(results: Sequence[Mapping[str, Any]], direction: str) -> set[str]:
    values = [float(item["metric_value"]) for item in results]
    best = max(values) if direction == "maximize" else min(values)
    return {
        str(item["intent_identity"])
        for item in results
        if float(item["metric_value"]) == best
    }


def validate_selection_decision(
    plan: Mapping[str, Any], decision: Mapping[str, Any]
) -> None:
    """Validate full-family accounting and a deterministic selection decision."""
    validate_selection_plan(plan)
    if not isinstance(decision, Mapping):
        raise ResearchSelectionError("selection decision must be an object")
    _exact_keys(
        decision,
        {
            "schema_version",
            "document_type",
            "family_identity",
            "decision",
            "selected_intent_identity",
            "candidate_results",
            "decision_reason",
            "generation_timestamp",
            "decision_identity",
        },
        "selection decision",
    )
    if decision["schema_version"] != SCHEMA_VERSION:
        raise ResearchSelectionError("unsupported schema_version")
    if decision["document_type"] != "SELECTION_DECISION":
        raise ResearchSelectionError("document_type must be SELECTION_DECISION")
    if decision["family_identity"] != plan["family_identity"]:
        raise ResearchSelectionError("decision references the wrong family_identity")
    if decision["decision"] not in DECISIONS:
        raise ResearchSelectionError("decision is unsupported")
    results = _canonical_results(decision["candidate_results"])
    planned = set(plan["candidate_intent_identities"])
    observed = {item["intent_identity"] for item in results}
    if observed != planned or len(results) != plan["family_size"]:
        raise ResearchSelectionError("decision must account for the complete frozen candidate family")

    selected = decision["selected_intent_identity"]
    if decision["decision"] == "REJECT":
        if selected is not None:
            raise ResearchSelectionError("REJECT requires selected_intent_identity=null")
    else:
        selected = _sha256(selected, "selected_intent_identity")
        if selected not in planned:
            raise ResearchSelectionError("selected candidate is outside the frozen family")
        if selected not in _best_intents(results, plan["selection_direction"]):
            raise ResearchSelectionError("selected candidate is not best under the frozen metric direction")

    if decision["decision"] == "PROMOTE" and plan["claim_scope"] != "PROMOTION":
        raise ResearchSelectionError("an EXPLORATORY family cannot produce a PROMOTE decision")
    _non_empty(decision["decision_reason"], "decision_reason")
    _timestamp(decision["generation_timestamp"])
    _sha256(decision["decision_identity"], "decision_identity")
    if decision["decision_identity"] != compute_decision_identity(decision):
        raise ResearchSelectionError("decision_identity verification failed")


def build_selection_decision(
    *,
    plan: Mapping[str, Any],
    decision: str,
    candidate_results: Sequence[Mapping[str, Any]],
    selected_intent_identity: str | None,
    decision_reason: str,
    generation_timestamp: str,
) -> dict[str, Any]:
    validate_selection_plan(plan)
    results = sorted(
        (dict(item) for item in candidate_results),
        key=lambda item: str(item.get("intent_identity", "")),
    )
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "document_type": "SELECTION_DECISION",
        "family_identity": plan["family_identity"],
        "decision": decision,
        "selected_intent_identity": selected_intent_identity,
        "candidate_results": results,
        "decision_reason": decision_reason,
        "generation_timestamp": generation_timestamp,
        "decision_identity": "0" * 64,
    }
    document["decision_identity"] = compute_decision_identity(document)
    validate_selection_decision(plan, document)
    return document


def assert_promotion_eligible(plan: Mapping[str, Any], decision: Mapping[str, Any]) -> None:
    """Fail closed unless an exact, fully governed PROMOTE decision is valid."""
    validate_selection_decision(plan, decision)
    if decision["decision"] != "PROMOTE":
        raise ResearchSelectionError("selection decision is not PROMOTE")


def _load_json(path: str | Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ResearchSelectionError(f"cannot read JSON: {path}") from exc
    if not isinstance(value, dict):
        raise ResearchSelectionError(f"JSON document must be an object: {path}")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validate_plan_parser = sub.add_parser("validate-plan")
    validate_plan_parser.add_argument("plan")
    validate_decision_parser = sub.add_parser("validate-decision")
    validate_decision_parser.add_argument("plan")
    validate_decision_parser.add_argument("decision")
    promotion_parser = sub.add_parser("promotion-eligible")
    promotion_parser.add_argument("plan")
    promotion_parser.add_argument("decision")
    args = parser.parse_args()

    if args.command == "validate-plan":
        validate_selection_plan(_load_json(args.plan))
    else:
        plan = _load_json(args.plan)
        decision = _load_json(args.decision)
        if args.command == "promotion-eligible":
            assert_promotion_eligible(plan, decision)
        else:
            validate_selection_decision(plan, decision)
    print("PASS")


if __name__ == "__main__":
    main()
