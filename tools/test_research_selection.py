from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tools.research_selection import (
    ResearchSelectionError,
    assert_promotion_eligible,
    build_selection_decision,
    build_selection_plan,
    compute_decision_identity,
    compute_family_identity,
    validate_selection_decision,
    validate_selection_plan,
)


A = "a" * 64
B = "b" * 64
C = "c" * 64
MA = "1" * 64
MB = "2" * 64
MC = "3" * 64
TS = "2026-09-12T00:00:00Z"


def promotion_plan(**overrides):
    values = {
        "family_id": "btc-width-family-v1",
        "claim_scope": "PROMOTION",
        "evidence_class": "CROSS_WINDOW_ROBUSTNESS",
        "validation_design": "FROZEN_CROSS_WINDOW",
        "candidate_intent_identities": [A, B, C],
        "selection_metric": "net_return_pct",
        "selection_direction": "maximize",
        "selection_rule": "Choose the highest frozen cross-window net return; ties remain co-winners.",
        "selection_bias_control": {
            "method": "DEFLATED_SHARPE_RATIO",
            "description": "Adjust the family-level performance claim for selection over multiple candidates.",
        },
        "generation_timestamp": TS,
    }
    values.update(overrides)
    return build_selection_plan(**values)


def results():
    return [
        {"intent_identity": A, "manifest_identity": MA, "metric_value": 1.0},
        {"intent_identity": B, "manifest_identity": MB, "metric_value": 3.0},
        {"intent_identity": C, "manifest_identity": MC, "metric_value": 2.0},
    ]


def test_exploratory_family_may_explicitly_declare_no_correction() -> None:
    plan = build_selection_plan(
        family_id="explore-v1",
        claim_scope="EXPLORATORY",
        evidence_class="DEVELOPMENT_REUSE",
        validation_design="IN_SAMPLE_DEVELOPMENT",
        candidate_intent_identities=[A, B],
        selection_metric="diagnostic_score",
        selection_direction="maximize",
        selection_rule="Diagnostic ranking only; no promotion claim.",
        selection_bias_control={
            "method": "NONE_EXPLORATORY",
            "description": "Exploration only; results cannot be promoted from this family.",
        },
        generation_timestamp=TS,
    )
    validate_selection_plan(plan)
    decision = build_selection_decision(
        plan=plan,
        decision="KEEP_RESEARCH",
        candidate_results=results()[:2],
        selected_intent_identity=B,
        decision_reason="Keep the stronger diagnostic candidate for another development cycle.",
        generation_timestamp=TS,
    )
    validate_selection_decision(plan, decision)
    with pytest.raises(ResearchSelectionError, match="not PROMOTE"):
        assert_promotion_eligible(plan, decision)


def test_exploratory_family_cannot_promote() -> None:
    plan = build_selection_plan(
        family_id="explore-v2",
        claim_scope="EXPLORATORY",
        evidence_class="CROSS_WINDOW_ROBUSTNESS",
        validation_design="FROZEN_CROSS_WINDOW",
        candidate_intent_identities=[A, B],
        selection_metric="score",
        selection_direction="maximize",
        selection_rule="Rank only.",
        selection_bias_control={
            "method": "HOLM",
            "description": "Exploratory family still does not authorize promotion.",
        },
        generation_timestamp=TS,
    )
    with pytest.raises(ResearchSelectionError, match="EXPLORATORY family"):
        build_selection_decision(
            plan=plan,
            decision="PROMOTE",
            candidate_results=results()[:2],
            selected_intent_identity=B,
            decision_reason="Should be blocked.",
            generation_timestamp=TS,
        )


def test_promotion_rejects_none_exploratory_bias_control() -> None:
    with pytest.raises(ResearchSelectionError, match="non-exploratory"):
        promotion_plan(
            selection_bias_control={
                "method": "NONE_EXPLORATORY",
                "description": "No adjustment.",
            }
        )


def test_promotion_rejects_development_reuse_and_in_sample_design() -> None:
    with pytest.raises(ResearchSelectionError, match="DEVELOPMENT_REUSE"):
        promotion_plan(evidence_class="DEVELOPMENT_REUSE")
    with pytest.raises(ResearchSelectionError, match="IN_SAMPLE_DEVELOPMENT"):
        promotion_plan(validation_design="IN_SAMPLE_DEVELOPMENT")


def test_family_size_is_bound_to_frozen_candidate_set() -> None:
    plan = promotion_plan()
    tampered = copy.deepcopy(plan)
    tampered["family_size"] = 231
    tampered["family_identity"] = compute_family_identity(tampered)
    with pytest.raises(ResearchSelectionError, match="family_size"):
        validate_selection_plan(tampered)


def test_family_identity_detects_post_result_candidate_insertion() -> None:
    plan = promotion_plan(candidate_intent_identities=[A, B])
    tampered = copy.deepcopy(plan)
    tampered["candidate_intent_identities"].append(C)
    tampered["family_size"] = 3
    with pytest.raises(ResearchSelectionError, match="family_identity"):
        validate_selection_plan(tampered)


def test_multi_candidate_family_cannot_claim_single_candidate_control() -> None:
    with pytest.raises(ResearchSelectionError, match="family_size=1"):
        promotion_plan(
            selection_bias_control={
                "method": "PREDECLARED_SINGLE_CANDIDATE",
                "description": "Invalid for a multi-candidate family.",
            }
        )


def test_predeclared_single_candidate_can_be_promotion_eligible() -> None:
    plan = promotion_plan(
        candidate_intent_identities=[A],
        selection_bias_control={
            "method": "PREDECLARED_SINGLE_CANDIDATE",
            "description": "One candidate was frozen before evaluation; no within-family multiplicity exists.",
        },
    )
    decision = build_selection_decision(
        plan=plan,
        decision="PROMOTE",
        candidate_results=[results()[0]],
        selected_intent_identity=A,
        decision_reason="The sole predeclared candidate met the frozen promotion rule.",
        generation_timestamp=TS,
    )
    assert_promotion_eligible(plan, decision)


def test_promotion_decision_must_account_for_every_frozen_candidate() -> None:
    plan = promotion_plan()
    with pytest.raises(ResearchSelectionError, match="complete frozen candidate family"):
        build_selection_decision(
            plan=plan,
            decision="PROMOTE",
            candidate_results=results()[:2],
            selected_intent_identity=B,
            decision_reason="Missing one losing candidate must not be allowed.",
            generation_timestamp=TS,
        )


def test_selected_candidate_must_win_frozen_metric_direction() -> None:
    plan = promotion_plan()
    with pytest.raises(ResearchSelectionError, match="not best"):
        build_selection_decision(
            plan=plan,
            decision="PROMOTE",
            candidate_results=results(),
            selected_intent_identity=A,
            decision_reason="Post-hoc preference must not override the frozen metric.",
            generation_timestamp=TS,
        )


def test_valid_multi_candidate_promotion_passes() -> None:
    plan = promotion_plan()
    decision = build_selection_decision(
        plan=plan,
        decision="PROMOTE",
        candidate_results=results(),
        selected_intent_identity=B,
        decision_reason="B is best under the frozen metric and governed family-level selection rule.",
        generation_timestamp=TS,
    )
    assert_promotion_eligible(plan, decision)


def test_minimize_direction_is_enforced() -> None:
    plan = promotion_plan(selection_direction="minimize", selection_metric="max_drawdown_pct")
    decision = build_selection_decision(
        plan=plan,
        decision="PROMOTE",
        candidate_results=results(),
        selected_intent_identity=A,
        decision_reason="A has the minimum frozen metric.",
        generation_timestamp=TS,
    )
    assert_promotion_eligible(plan, decision)


def test_decision_identity_detects_result_tampering() -> None:
    plan = promotion_plan()
    decision = build_selection_decision(
        plan=plan,
        decision="PROMOTE",
        candidate_results=results(),
        selected_intent_identity=B,
        decision_reason="Frozen decision.",
        generation_timestamp=TS,
    )
    tampered = copy.deepcopy(decision)
    tampered["candidate_results"][1]["metric_value"] = 30.0
    with pytest.raises(ResearchSelectionError, match="decision_identity"):
        validate_selection_decision(plan, tampered)


def test_reject_decision_has_no_selected_candidate() -> None:
    plan = promotion_plan()
    decision = build_selection_decision(
        plan=plan,
        decision="REJECT",
        candidate_results=results(),
        selected_intent_identity=None,
        decision_reason="No candidate meets the predeclared economic threshold.",
        generation_timestamp=TS,
    )
    validate_selection_decision(plan, decision)
    with pytest.raises(ResearchSelectionError, match="not PROMOTE"):
        assert_promotion_eligible(plan, decision)


def test_schema_tracks_validator_enums_and_required_selection_fields() -> None:
    schema_path = Path(__file__).resolve().parents[1] / "artifacts/experiments/selection.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    plan_schema = schema["$defs"]["selectionPlan"]
    required = set(plan_schema["required"])
    assert {
        "family_id",
        "claim_scope",
        "candidate_intent_identities",
        "family_size",
        "selection_metric",
        "selection_direction",
        "selection_rule",
        "selection_bias_control",
        "validation_design",
        "evidence_class",
        "family_identity",
    } <= required
    methods = set(schema["$defs"]["biasControl"]["properties"]["method"]["enum"])
    assert "NONE_EXPLORATORY" in methods
    assert "DEFLATED_SHARPE_RATIO" in methods
